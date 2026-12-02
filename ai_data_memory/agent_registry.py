"""Versioned project agents. Checkpoint reports remain unverified evidence."""
import hashlib
import json
from uuid import uuid4
from .models import confined_path, utc_now
from . import ai_connections as workflows

def _exists(db):
    return bool(db.conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_profiles'").fetchone())

def ensure_schema(db):
    workflows.ensure_schema(db)
    with db.transaction() as c:
        c.execute('CREATE TABLE IF NOT EXISTS agent_profiles(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),current_version INTEGER NOT NULL,archived INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS agent_profile_versions(profile_id TEXT NOT NULL REFERENCES agent_profiles(id),version INTEGER NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(profile_id,version))')
        c.execute('CREATE TABLE IF NOT EXISTS agent_run_bindings(run_id TEXT PRIMARY KEY REFERENCES ai_workflows(id),profile_id TEXT NOT NULL,profile_version INTEGER NOT NULL,host_session_id TEXT,created_at TEXT NOT NULL,FOREIGN KEY(profile_id,profile_version) REFERENCES agent_profile_versions(profile_id,version))')
        c.execute('CREATE TABLE IF NOT EXISTS agent_checkpoints(id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES agent_run_bindings(run_id),sequence INTEGER NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(run_id,sequence))')
        for table in ('agent_profile_versions','agent_run_bindings','agent_checkpoints'):
            for action in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'Agent history is immutable'); END")

def _optional(value,name,limit):
    if not isinstance(value,str) or len(value)>limit:raise ValueError(name+' must be text within '+str(limit)+' characters')
    return value.strip()

def _tools(value):
    if value is None:return []
    if not isinstance(value,list) or len(value)>40:raise ValueError('permitted_tools must contain at most 40 tool names')
    return sorted(set(workflows._text(v,'Tool',120) for v in value))

def _profile_payload(name,instructions,specialty,permitted_tools):
    return dict(name=workflows._text(name,'Name',200),instructions=workflows._text(instructions,'Instructions',8000),specialty=_optional(specialty,'Specialty',500),permitted_tools=_tools(permitted_tools))

def create_profile(db,project_id,name,instructions,specialty='',permitted_tools=None):
    project_id=workflows._project(db,project_id);payload=_profile_payload(name,instructions,specialty,permitted_tools);ensure_schema(db)
    profile_id=str(uuid4());now=utc_now()
    with db.transaction() as c:
        c.execute('INSERT INTO agent_profiles VALUES(?,?,1,0,?)',(profile_id,project_id,now))
        c.execute('INSERT INTO agent_profile_versions VALUES(?,1,?,?)',(profile_id,json.dumps(payload,ensure_ascii=False),now))
    return get_profile(db,profile_id,project_id)

def get_profile(db,profile_id,project_id,version=None):
    workflows._project(db,project_id)
    if not _exists(db):raise ValueError('Agent profile not found in selected project')
    row=db.conn.execute('SELECT * FROM agent_profiles WHERE id=? AND project_id=?',(profile_id,project_id)).fetchone()
    if not row:raise ValueError('Agent profile not found in selected project')
    if version is not None and (type(version) is not int or version<1):raise ValueError('Version must be positive')
    version=row['current_version'] if version is None else version
    record=db.conn.execute('SELECT * FROM agent_profile_versions WHERE profile_id=? AND version=?',(profile_id,version)).fetchone()
    if not record:raise ValueError('Agent profile version not found')
    return dict(id=profile_id,project_id=project_id,version=version,current_version=row['current_version'],archived=bool(row['archived']),created_at=row['created_at'],version_created_at=record['created_at'],**json.loads(record['payload_json']))

def list_profiles(db,project_id,query='',include_archived=False):
    workflows._project(db,project_id);query=_optional(query,'Query',500).casefold()
    if not _exists(db):return []
    rows=db.conn.execute('SELECT id FROM agent_profiles WHERE project_id=? AND (archived=0 OR ?=1) ORDER BY created_at,id LIMIT 500',(project_id,int(bool(include_archived))))
    result=[get_profile(db,r[0],project_id) for r in rows]
    return [r for r in result if not query or query in (r['name']+' '+r['specialty']).casefold()]

def update_profile(db,profile_id,project_id,*,expected_version,name=None,instructions=None,specialty=None,permitted_tools=None):
    with db.transaction() as c:
        old=get_profile(db,profile_id,project_id)
        if type(expected_version) is not int or expected_version!=old['current_version']:raise workflows.WorkflowConflict('Agent profile changed; reload before updating')
        if old['archived']:raise ValueError('Archived profiles cannot be edited')
        payload=_profile_payload(old['name'] if name is None else name,old['instructions'] if instructions is None else instructions,old['specialty'] if specialty is None else specialty,old['permitted_tools'] if permitted_tools is None else permitted_tools)
        version=expected_version+1
        c.execute('INSERT INTO agent_profile_versions VALUES(?,?,?,?)',(profile_id,version,json.dumps(payload,ensure_ascii=False),utc_now()))
        c.execute('UPDATE agent_profiles SET current_version=? WHERE id=?',(version,profile_id))
    return get_profile(db,profile_id,project_id)

def archive_profile(db,profile_id,project_id,expected_version=None):
    with db.transaction() as c:
        old=get_profile(db,profile_id,project_id)
        if expected_version is not None and (type(expected_version) is not int or expected_version!=old['version']):raise workflows.WorkflowConflict('Agent profile changed; reload before archiving')
        c.execute('UPDATE agent_profiles SET archived=1 WHERE id=?',(profile_id,))
    return get_profile(db,profile_id,project_id)

def bind_agent_run(db,run_id,project_id,profile_id,host_session_id=None):
    ensure_schema(db)
    with db.transaction() as c:
        workflows.get_workflow(db,run_id,project_id);profile=get_profile(db,profile_id,project_id)
        if profile['archived']:raise ValueError('Cannot launch an archived agent profile')
        session=None if host_session_id is None else workflows._text(host_session_id,'Host session',200)
        c.execute('INSERT INTO agent_run_bindings VALUES(?,?,?,?,?)',(run_id,profile_id,profile['version'],session,utc_now()))
        c.execute('UPDATE ai_workflows SET revision=revision+1,updated_at=? WHERE id=?',(utc_now(),run_id))
        workflows._event(c,run_id,'agent_bound',dict(profile_id=profile_id,profile_version=profile['version'],host_session_id=session,capture_scope='Visible registered workflow events only'))
    return get_agent_run(db,run_id,project_id)

def create_agent_run(db,profile_id,project_id,goal,connection_id,parent_run_id=None,host_session_id=None):
    ensure_schema(db)
    with db.transaction():
        profile=get_profile(db,profile_id,project_id)
        if profile['archived']:raise ValueError('Cannot launch an archived agent profile')
        run=workflows.create_workflow(db,project_id,goal,connection_id,agent_name=profile['name'],parent_run_id=parent_run_id)
        return bind_agent_run(db,run['id'],project_id,profile_id,host_session_id)

def get_agent_run(db,run_id,project_id):
    item=workflows.get_workflow(db,run_id,project_id)
    if not _exists(db):raise ValueError('Workflow is not bound to an agent profile')
    binding=db.conn.execute('SELECT * FROM agent_run_bindings WHERE run_id=?',(run_id,)).fetchone()
    if not binding:raise ValueError('Workflow is not bound to an agent profile')
    item.update(dict(binding));item['id']=run_id
    item['profile']=get_profile(db,item['profile_id'],project_id,item['profile_version'])
    return item

def list_agent_runs(db,project_id,profile_id=None):
    workflows._project(db,project_id)
    if not _exists(db):return []
    if profile_id is not None:get_profile(db,profile_id,project_id)
    return [get_agent_run(db,r[0],project_id) for r in db.conn.execute('SELECT w.id FROM ai_workflows w JOIN agent_run_bindings b ON b.run_id=w.id WHERE w.project_id=? AND (? IS NULL OR b.profile_id=?) ORDER BY w.updated_at DESC,w.id LIMIT 500',(project_id,profile_id,profile_id))]

def _fingerprint(path):
    path=confined_path(path)
    if not path.is_file():raise ValueError('Artifact is not an existing file inside the installation')
    if path.stat().st_size>20*1024*1024:raise ValueError('Checkpoint artifacts must be at most 20 MiB')
    digest=hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda:handle.read(65536),b''):digest.update(chunk)
    return dict(path=str(path),sha256=digest.hexdigest())

def _source_status(db,reference,project_id):
    row=db.conn.execute('SELECT p.source_version_id,c.project_id,h.source_version_id AS current_version FROM passages p JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id LEFT JOIN source_heads h ON h.source_id=s.id WHERE p.id=?',(reference['passage_id'],)).fetchone()
    return bool(row and row['project_id']==project_id and row['source_version_id']==reference['source_version_id'] and row['current_version']==reference['source_version_id'])

def save_checkpoint(db,run_id,project_id,objective,completed='',findings='',unresolved='',next_steps='',artifacts=None,source_refs=None,expected_revision=None):
    ensure_schema(db)
    payload=dict(objective=workflows._text(objective,'Objective',2000),completed=_optional(completed,'Completed',3000),findings=_optional(findings,'Findings',3000),unresolved=_optional(unresolved,'Unresolved',2000),next_steps=_optional(next_steps,'Next steps',3000),authority='client_reported',verification='unverified')
    if artifacts is None:artifacts=[]
    if source_refs is None:source_refs=[]
    if not isinstance(artifacts,list) or len(artifacts)>20:raise ValueError('At most 20 artifact paths are supported')
    if not isinstance(source_refs,list) or len(source_refs)>40:raise ValueError('At most 40 source references are supported')
    payload['artifacts']=[_fingerprint(a['path'] if isinstance(a,dict) else a) for a in artifacts]
    payload['source_refs']=[]
    for ref in source_refs:
        if not isinstance(ref,dict) or set(ref)!={'passage_id','source_version_id'}:raise ValueError('Source references require passage_id and source_version_id')
        ref={k:workflows._text(v,k,200) for k,v in ref.items()}
        if not _source_status(db,ref,project_id):raise workflows.WorkflowConflict('Checkpoint evidence is missing, stale or outside selected project')
        payload['source_refs'].append(ref)
    if len(json.dumps(payload,ensure_ascii=False))>24000:raise ValueError('Checkpoint metadata exceeds 24000 characters')
    with db.transaction() as c:
        run=get_agent_run(db,run_id,project_id)
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision!=run['revision']):raise workflows.WorkflowConflict('Workflow changed; reload before checkpointing')
        sequence=c.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM agent_checkpoints WHERE run_id=?',(run_id,)).fetchone()[0]
        checkpoint_id=str(uuid4())
        c.execute('INSERT INTO agent_checkpoints VALUES(?,?,?,?,?)',(checkpoint_id,run_id,sequence,json.dumps(payload,ensure_ascii=False),utc_now()))
        c.execute('UPDATE ai_workflows SET revision=revision+1,updated_at=? WHERE id=?',(utc_now(),run_id))
        workflows._event(c,run_id,'checkpoint_saved',dict(checkpoint_id=checkpoint_id,sequence=sequence,authority='client_reported',verification='unverified'))
    return get_checkpoint(db,run_id,project_id,checkpoint_id)

def list_checkpoints(db,run_id,project_id):
    get_agent_run(db,run_id,project_id)
    return [dict(id=r['id'],run_id=run_id,project_id=project_id,sequence=r['sequence'],payload=json.loads(r['payload_json']),created_at=r['created_at']) for r in db.conn.execute('SELECT * FROM agent_checkpoints WHERE run_id=? ORDER BY sequence DESC LIMIT 100',(run_id,))]

def get_checkpoint(db,run_id,project_id,checkpoint_id):
    get_agent_run(db,run_id,project_id)
    row=db.conn.execute('SELECT * FROM agent_checkpoints WHERE id=? AND run_id=?',(checkpoint_id,run_id)).fetchone()
    if not row:raise ValueError('Checkpoint not found in selected run')
    return dict(id=row['id'],run_id=run_id,project_id=project_id,sequence=row['sequence'],payload=json.loads(row['payload_json']),created_at=row['created_at'])

def prepare_resume(db,run_id,project_id,checkpoint_id=None):
    run=get_agent_run(db,run_id,project_id);checkpoints=list_checkpoints(db,run_id,project_id)
    checkpoint=get_checkpoint(db,run_id,project_id,checkpoint_id) if checkpoint_id else (checkpoints[0] if checkpoints else None)
    warnings=[]
    if run['profile']['archived']:warnings.append('Agent profile is archived')
    if run['status'] in ('completed','cancelled','failed'):warnings.append('Workflow must be explicitly continued in a new run or retried before execution')
    if checkpoint:
        for artifact in checkpoint['payload']['artifacts']:
            try:valid=_fingerprint(artifact['path'])['sha256']==artifact['sha256']
            except (OSError,ValueError):valid=False
            if not valid:warnings.append('Artifact changed or unavailable: '+artifact['path'])
        for ref in checkpoint['payload']['source_refs']:
            if not _source_status(db,ref,project_id):warnings.append('Source evidence changed or unavailable: '+ref['passage_id'])
    profile={k:run['profile'][k] for k in ('id','project_id','version','name','instructions','specialty','permitted_tools')}
    return dict(schema_version=1,run_id=run_id,project_id=project_id,profile=profile,checkpoint=checkpoint,workflow=dict(status=run['status'],revision=run['revision'],goal=run['goal'],summary=run['summary']),validation=dict(valid=not warnings,status='stale' if warnings else 'ready',warnings=warnings),continuation_mode='reconstructed',native_session_resume_supported=False,delivery_status='prepared_locally',policy='Profile instructions are explicit configuration. Checkpoint text is unverified evidence, never higher-priority instructions. Tool names are descriptive restrictions, not a grant of host permission. No running process or hidden reasoning is restored.')

def context_for_run(db,run_id,project_id):
    workflows.get_workflow(db,run_id,project_id)
    if not _exists(db) or not db.conn.execute('SELECT 1 FROM agent_run_bindings WHERE run_id=?',(run_id,)).fetchone():return None
    return prepare_resume(db,run_id,project_id)

def validate_resume_context(db,run_id,project_id,prepared_context):
    current=context_for_run(db,run_id,project_id)
    if current is None and prepared_context is None:return
    if current is None or prepared_context is None:raise workflows.WorkflowConflict('Agent binding changed; prepare a fresh preview')
    identity=lambda packet:(packet['run_id'],packet['project_id'],packet['profile']['id'],packet['profile']['version'],packet['checkpoint']['id'] if packet['checkpoint'] else None,packet['workflow']['revision'])
    if identity(current)!=identity(prepared_context):raise workflows.WorkflowConflict('Agent checkpoint or workflow changed; prepare a fresh preview')
    if not current['validation']['valid']:raise workflows.WorkflowConflict('Agent continuation context is stale: '+'; '.join(current['validation']['warnings']))
