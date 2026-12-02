"""Read-only snapshots for the memory brief and observable recall activity."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parent

def read_brief(project_id, database_path=None):
    if not project_id:return None
    from ai_data_memory.working_memory_brief import build_project_brief
    path=Path(database_path or ROOT/'data/memory.sqlite').resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA query_only=ON');conn.execute('PRAGMA temp_store=MEMORY')
        conn.execute('BEGIN')
        packet=build_project_brief(SimpleNamespace(conn=conn,path=path),project_id,max_chars=12000,persist=False)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_workflows'").fetchone():
            row=conn.execute("SELECT id,goal,summary,status,updated_at FROM ai_workflows WHERE project_id=? AND parent_run_id IS NULL AND status IN ('queued','running','waiting') ORDER BY updated_at DESC LIMIT 1",(packet['project_id'],)).fetchone()
            if row:packet['recorded_workflow']=dict(row,authority='client_reported',verification='unverified')
        return packet

def read_activity(project_id=None):
    path=ROOT/'data/working-memory/latest-activity.json'
    try:
        if path.stat().st_size>200000:return None
        packet=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(packet,dict) or not isinstance(packet.get('events'),list):return None
        if project_id and packet.get('project_id')!=project_id:return None
        return packet
    except (OSError,ValueError,TypeError):return None

def section_entries(packet,key):
    sections=(packet or {}).get('sections',{})
    value=sections.get(key,[]) if isinstance(sections,dict) else []
    if isinstance(value,dict):value=value.get('entries',value.get('items',[]))
    if isinstance(value,str):return [dict(text=value)]
    return [x if isinstance(x,dict) else dict(text=str(x)) for x in value] if isinstance(value,list) else []

def compact_brief(packet):
    if not packet:return 'Choose a project to see its goal, current decisions, and where to resume.'
    lines=[]
    for key,label in [('goal','GOAL'),('next_steps','RESUME'),('blockers','BLOCKED')]:
        workflow=packet.get('recorded_workflow') if key=='next_steps' else None
        entries=[dict(text=workflow.get('summary') or workflow['goal'])] if workflow else section_entries(packet,key)
        if workflow:label='RESUME · RECORDED WORK'
        if entries:
            text=entries[0].get('text',entries[0].get('quote',''))
            lines.append(label+'\n'+str(text).strip()[:125]+('…' if len(str(text))>125 else ''))
        if len(lines)>=2:break
    if not lines:lines=['No supported goal or next step extracted yet. Open the brief for coverage and recorded reports.']
    return '\n\n'.join(lines)


def read_original_source(passage_id,database_path=None):
    from ai_data_memory.search import BASE_SELECT,_result
    path=Path(database_path or ROOT/'data/memory.sqlite').resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
        row=conn.execute(BASE_SELECT+' WHERE p.id=?',(passage_id,)).fetchone()
        if row is None:raise ValueError('The original passage is unavailable')
        packet=_result(SimpleNamespace(conn=conn),row)
        if packet.get('source_kind')!='chat':packet['authority']='external_claim'
        return packet
