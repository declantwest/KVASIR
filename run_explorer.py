"""Read-only graph and record queries shared by the desktop explorer."""
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
STOP = set('the and for that this with from have has was were are you your our can will not into when then they their its all but just about memory memories saved information project using'.split())

@contextmanager
def connect(path):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    db.execute('BEGIN')
    try:
        yield db
    finally:
        db.close()

def graph_inputs(db):
    """Read only graph-visible rows before the expensive similarity calculation."""
    nodes = []
    for r in db.execute('SELECT * FROM projects ORDER BY name'):
        nodes.append(dict(id='project:'+r['id'], title=r['name'], type='project', project=r['id'], text=r['description']))
    for r in db.execute('''SELECT c.*, COALESCE(k.summary,'') summary FROM chats c
        LEFT JOIN sources s ON s.chat_id=c.id LEFT JOIN source_heads h ON h.source_id=s.id
        LEFT JOIN catalogs k ON k.source_version_id=h.source_version_id ORDER BY c.updated_at DESC'''):
        nodes.append(dict(id='chat:'+r['id'], title=r['title'].strip(), type='chat', project=r['project_id'], text=r['summary'], updated=r['updated_at'], source_uri=r['source_uri']))
    for r in db.execute('''SELECT k.* FROM knowledge_records k WHERE NOT EXISTS
        (SELECT 1 FROM knowledge_records newer WHERE newer.supersedes_id=k.id)
        AND NOT EXISTS (
            SELECT 1 FROM knowledge_evidence e
            JOIN passages p ON p.id=e.passage_id
            JOIN source_versions v ON v.id=p.source_version_id
            LEFT JOIN source_heads h ON h.source_id=v.source_id
            WHERE e.record_id=k.id AND
                (h.source_version_id IS NULL OR h.source_version_id<>p.source_version_id)
        ) ORDER BY k.created_at DESC'''):
        nodes.append(dict(id='knowledge:'+r['id'], title=r['title'], text=r['text'], type='knowledge', project=r['project_id'], verification=r['verification'], authority=r['authority']))
    # Derived memory neurons retain original source identity and authority.
    working_rows=[]
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='working_memory_records'").fetchone():
        from ai_data_memory.working_memory_resolution import resolve_working_memory
        rows=[dict(r) for r in db.execute("""SELECT w.*,s.kind AS source_kind,s.chat_id,1 AS current
            FROM working_memory_records w JOIN source_heads h ON h.source_version_id=w.source_version_id
            JOIN sources s ON s.id=w.source_id ORDER BY COALESCE(w.source_created_at,w.created_at) DESC,w.id LIMIT 1500""")]
        resolved=resolve_working_memory(rows)
        working_rows=[r for r in resolved['records'] if r['resolution']['status'] not in {'superseded','historical_source','expired'}][:300]
        for r in working_rows:
            nodes.append(dict(id='working:'+r['id'],type='knowledge',derived_memory=True,
                title=r['kind'].replace('_',' ').title()+' · '+r['quote'][:75],text=r['quote'],
                project=r['project_id'],verification=r['verification'],authority=r['authority'],
                source_uri=r['source_uri'],passage_id=r['passage_id'],updated=r['source_created_at'],
                memory_state=r['resolution']['status']))
    # One node per stable identity, even if a chat has multiple sources.
    nodes = list({n['id']:n for n in nodes}.values())
    # Distinct imported files can share a basename; keep both, with their paths.
    title_counts = Counter((n['project'], n['type'], n['title']) for n in nodes)
    for n in nodes:
        if (n['type']=='chat' and n.get('source_uri','').startswith('file:')
                and title_counts[(n['project'], n['type'], n['title'])]>1):
            n['title'] += ' · ' + unquote(urlparse(n['source_uri']).path).lstrip('/')
    ids = {n['id'] for n in nodes}
    edges = []
    def edge(a,b,w,reason,kind):
        if a in ids and b in ids and a != b:
            edges.append(dict(source=a,target=b,weight=w,reason=reason,kind=kind))
    for n in nodes:
        if n['type'] != 'project': edge('project:'+str(n['project']),n['id'],.2,'Belongs to project','project')
    for r in db.execute('SELECT * FROM knowledge_links'):
        edge('knowledge:'+r['from_id'],'knowledge:'+r['to_id'],1,r['relation'],'recorded')
    for r in db.execute('''SELECT DISTINCT e.record_id,s.chat_id FROM knowledge_evidence e JOIN passages p ON p.id=e.passage_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id'''):
        edge('knowledge:'+r['record_id'],'chat:'+str(r['chat_id']),.7,'Supported by this chat','evidence')
    for r in working_rows:
        edge('working:'+r['id'],'chat:'+str(r['chat_id']),.8,'Original source passage · '+r['authority'],'evidence')
    return dict(nodes=nodes,edges=edges)


def graph(db, previous=None):
    # Fingerprint actual inputs, not row counts/timestamps or data_version from
    # short-lived connections. This catches edits/deletions and source changes,
    # while embedding-index bookkeeping does not invalidate the graph.
    payload=graph_inputs(db)
    input_revision=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    if previous is not None and previous.get('input_revision')==input_revision:
        return dict(previous)
    nodes,edges=payload['nodes'],payload['edges']
    def edge(a,b,w,reason,kind):
        edges.append(dict(source=a,target=b,weight=w,reason=reason,kind=kind))
    content = [n for n in nodes if n['type'] != 'project' and not n.get('derived_memory')]
    terms = [Counter(w for w in re.findall(r'[a-z][a-z0-9-]{2,}', (n['title']+' '+n['text']).lower()) if w not in STOP) for n in content]
    df = Counter(w for t in terms for w in t)
    vectors = [{w:(1+math.log(c))*math.log(1+len(content)/(1+df[w])) for w,c in t.items()} for t in terms]
    norms = [math.sqrt(sum(v*v for v in t.values())) or 1 for t in vectors]
    pairs = {}
    for i,a in enumerate(vectors):
        ranked = []
        for j,b in enumerate(vectors):
            if j == i: continue
            shared = a.keys() & b.keys()
            score = sum(a[w]*b[w] for w in shared)/(norms[i]*norms[j])
            if score >= .16:
                words = sorted(shared,key=lambda w:a[w]*b[w],reverse=True)[:5]
                ranked.append((score,j,words))
        for score,j,words in sorted(ranked,reverse=True)[:4]:
            pairs[tuple(sorted((i,j)))] = (score,words)
    for (i,j),(score,words) in pairs.items():
        edge(content[i]['id'],content[j]['id'],round(score,3),'Shared terms: '+', '.join(words),'similarity')
    payload = dict(nodes=nodes,edges=edges)
    payload['revision'] = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()[:16]
    payload['input_revision']=input_revision
    return payload

def detail(db, identity):
    kind, key = identity.split(':',1)
    tables = {'project':'projects','chat':'chats','knowledge':'knowledge_records','working':'working_memory_records'}
    if kind not in tables: return None
    row = db.execute('SELECT * FROM '+tables[kind]+' WHERE id=?',(key,)).fetchone()
    if not row: return None
    result = dict(row)
    if kind == 'working':
        result['evidence']=[dict(r) for r in db.execute('''SELECT w.quote,p.text,p.role,p.created_at,p.locator,s.uri,
            p.source_version_id,h.source_version_id=p.source_version_id AS current_source
            FROM working_memory_records w JOIN passages p ON p.id=w.passage_id
            JOIN sources s ON s.id=w.source_id LEFT JOIN source_heads h ON h.source_id=s.id WHERE w.id=?''',(key,))]
        result['history']=[dict(r) for r in db.execute('SELECT * FROM working_memory_records WHERE source_id=? AND kind=? AND quote=? ORDER BY created_at DESC',(row['source_id'],row['kind'],row['quote']))]
    elif kind == 'knowledge':
        result['evidence'] = [dict(r) for r in db.execute('''SELECT e.quote,p.text,p.role,p.created_at,p.locator,s.uri,
            p.source_version_id, h.source_version_id=p.source_version_id AS current_source
            FROM knowledge_evidence e JOIN passages p ON p.id=e.passage_id
            JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
            LEFT JOIN source_heads h ON h.source_id=s.id WHERE e.record_id=?''',(key,))]
        result['history'] = [dict(r) for r in db.execute('''WITH RECURSIVE past AS
            (SELECT * FROM knowledge_records WHERE id=? UNION ALL SELECT k.* FROM knowledge_records k
            JOIN past ON k.id=past.supersedes_id) SELECT * FROM past''',(key,))]
    elif kind == 'chat':
        result['passages'] = [dict(r) for r in db.execute('''SELECT p.*,s.uri FROM passages p
            JOIN source_heads h ON h.source_version_id=p.source_version_id JOIN sources s ON s.id=h.source_id
            WHERE s.chat_id=? ORDER BY p.ordinal''',(key,))]
    return result
