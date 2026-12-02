"""Local conversation archive; never indexed as independent memory."""
import json,os,uuid
from datetime import datetime,timezone
from .models import ROOT,confined_path

def save(scope,turns,identity=None):
    identity=identity or str(uuid.uuid4());uuid.UUID(identity)
    folder=confined_path('data/conversations');folder.mkdir(parents=True,exist_ok=True)
    path=folder/(identity+'.json');stage=folder/(identity+'.tmp')
    payload=dict(id=identity,scope=scope,turns=turns,updated_at=datetime.now(timezone.utc).isoformat(),independent_evidence=False)
    stage.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(stage,path)
    return identity

def latest(scope):
    folder=confined_path('data/conversations')
    values=[]
    for p in folder.glob('*.json'):
        try:
            v=json.loads(p.read_text(encoding='utf-8'))
            if v.get('scope')==scope and isinstance(v.get('turns'),list):values.append(v)
        except (ValueError,OSError):continue
    return max(values,key=lambda v:v.get('updated_at',''),default=None)

def save_note(scope,question,answer,sources):
    folder=confined_path('data/project-notes');folder.mkdir(parents=True,exist_ok=True)
    path=folder/(str(uuid.uuid4())+'.md')
    content='# Project note\n\nQuestion: '+question+'\n\nGenerated answer (review against sources):\n\n'+answer+'\n\nProject: '+str(scope.get('project_id'))+'\n\nSources:\n'
    for s in sources:content+='- '+str(s.get('passage_id'))+' | revision '+str(s.get('source_version_id'))+' | '+str(s.get('source_uri'))+'\n'
    with path.open('x',encoding='utf-8') as f:f.write(content)
    if path.read_text(encoding='utf-8')!=content:raise OSError('Note read-back mismatch')
    return path
