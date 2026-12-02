"""Explicit user-memory commands only; existing store, immutable source, readback."""
import json,re,sqlite3,uuid
from pathlib import Path
from contextlib import closing
from urllib.parse import quote
from .database import Database
from .models import ROOT,confined_path,ChatInput,utc_now
from .importer import import_chat
from .service import save_memory
REMEMBER=re.compile(r'^remember\b(?:\s+(?:that|this)\b\s*:?\s*|\s*:\s*|\s+)(?P<claim>.*)$',re.I|re.S)
CORRECTION=re.compile(r'^(?:actually\s*,?\s*)?(?:change|update)\s+(?P<subject>.+?)\s+from\s+(?P<old>.+?)\s+to\s+(?P<new>.+?)(?:\s+and\s+remember\s+(?:that|it))?[.!]?$',re.I|re.S)
AMBIGUOUS=re.compile(r'^(?:this|that|it|what you (?:just )?said|the above|your (?:answer|suggestion|guess))\s*[.!]?$',re.I)
DECLARATIVE=re.compile(r'^(?:(?:i|we)\s+(?:prefer|want|use|like|need|am|are|have|chose|choose)|(?:my|our)\s+.+?\s+(?:is|are|uses?|should be)|use\s+.+?\s+(?:for|as)\s+|[\w ]{2,100}\s+(?:is|are)\s+)',re.I)
def _normal(value):return ' '.join(re.findall(r'[^\W_]+',str(value).casefold()))
def _subject(value):return ' '.join(w for w in _normal(value).split() if w not in {'my','our','the','a','an'})
def _declaration(text):
    text=str(text).strip().rstrip('.!')
    replacement=re.fullmatch(r'replace\s+(.+?):\s*use\s+(.+?)\s+instead of\s+(.+)',text,re.I)
    if replacement:
        subject=re.sub(r'\s+(?:material|colour|color|value)$','',replacement[1],flags=re.I)
        return subject,replacement[2]
    if re.search(r'[;\n]|\b(?:not|never|no|avoid|bad|better|worse|rather|but|and)\b',text,re.I):return None
    for pattern in (r'^(?:i\s+)?use\s+(.+?)\s+(?:as|for)\s+(.+)$',r'^i\s+prefer\s+(.+?)\s+for\s+(.+)$'):
        m=re.fullmatch(pattern,text,re.I)
        if m:return m[2],m[1]
    m=re.fullmatch(r'(?:(?:my|our)\s+)?(.+?)\s+(?:is|uses)\s+(.+)',text,re.I)
    return (m[1],m[2]) if m else None
_ALIAS_CONFIRM=re.compile(r"^(?:yes|right|exactly|correct)\b[^?\n]{0,100}?\bremember (?:that )?when i say (?P<alias>[^,\n]{2,100}?)[, ]+(?:this|that) is what i (?:am|'m) refer+ing to[.!]?$",re.I)
_ALIAS_EXPLICIT=re.compile(r"^(?:please\s+)?remember (?:that )?when i say (?P<alias>[^,\n]{2,100}?)[, ]+i mean (?P<target>[^?!\n]{2,120})[.!]?$",re.I)
_NATURAL_CORRECTION=re.compile(r'^actually,?\s+(?P<claim>(?:my|our)\s+[^?\n]{4,180})[.!]?$',re.I)
def _phrase(value):
    value=value.strip(' .“”"')
    return value if re.fullmatch(r"[\w][\w \-’']{1,119}",value) else ''
def _mentions(text,phrase):
    return bool(re.search(r'(?<!\w)'+re.escape(_normal(phrase))+r'(?!\w)',_normal(text)))
def parse_memory_request(question,history=None):
    question=str(question or '').strip()
    confirmed=_ALIAS_CONFIRM.fullmatch(question)
    explicit=_ALIAS_EXPLICIT.search(question)
    if confirmed or explicit:
        alias=_phrase((explicit or confirmed)['alias']);target=''
        if explicit:target=_phrase(explicit['target'])
        elif history and len(history)>=2 and [i['role'] for i in history[-2:]]==['user','assistant']:
            previous,answer=(i['content'] for i in history[-2:])
            candidates=list(dict.fromkeys(_phrase(x) for x in re.findall(r'\*\*([^*\n]{2,120})\*\*',answer)))
            if alias and _mentions(previous,alias) and len(candidates)==1:target=candidates[0]
        if alias and target and _normal(alias)!=_normal(target):
            return dict(operation='alias',claim=question,subject=alias,target=target)
        return dict(operation='clarify',answer=f'What should “{alias or "that name"}” mean? Tell me the full name and I’ll remember it.')
    natural=_NATURAL_CORRECTION.fullmatch(question)
    if natural:
        claim=natural['claim'];declaration=_declaration(claim)
        if declaration:return dict(operation='natural_correction',claim=claim,subject=declaration[0],new=declaration[1])
    match=REMEMBER.match(question)
    if match:
        claim=match['claim'].strip()
        if not claim or AMBIGUOUS.fullmatch(claim) or not DECLARATIVE.search(claim):
            return dict(operation='clarify',answer='State the fact you want me to remember explicitly, for example: Remember that I prefer concise answers. I will not turn my own suggestions into your preferences.')
        return dict(operation='remember',claim=claim)
    deliberate=bool(re.match(r'^actually\b',question,re.I) or re.search(r'\band remember (?:that|it)[.!]?$',question,re.I))
    if not deliberate:return None
    match=CORRECTION.match(question)
    if not match:
        if re.match(r'^actually\s*,?\s*(?:change|update)\b',question,re.I):return dict(operation='clarify',answer='Which saved fact should I change? State the subject and old and new values, for example: Actually change my project marker from copper to teal.')
        return None
    subject=match['subject'].strip();old=match['old'].strip();new=match['new'].strip().rstrip('.!')
    if _subject(subject) in {'this','that','it','one'} or not old or not new or max(len(subject),len(old),len(new))>150 or '\n' in question:return dict(operation='clarify',answer='Please name the saved subject and its old and new values explicitly before I change durable memory.')
    return dict(operation='explicit_correction',claim=question,subject=subject,old=old,new=new)
def _done(answer,sources=None,**fields):
    packet=dict(type='done',answer=answer,sources=sources or [],warnings=[],cancelled=False,route='memory');packet.update(fields);return packet
def _source(conn,decision_id):
    d=conn.execute('SELECT * FROM decisions WHERE id=?',(decision_id,)).fetchone()
    if d is None:raise RuntimeError('Saved decision is missing on readback')
    row=conn.execute('''SELECT p.id passage_id,p.source_version_id,p.role,p.text,p.created_at,s.id source_id,s.uri source_uri,s.kind source_kind,s.chat_id,c.project_id,c.title,j.name project_name,v.source_updated_at FROM passages p JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id LEFT JOIN projects j ON j.id=c.project_id WHERE p.id=?''',(d['passage_id'],)).fetchone()
    if row is None:raise RuntimeError('Original user passage is missing on readback')
    successor=conn.execute('SELECT id FROM decisions WHERE supersedes_id=?',(decision_id,)).fetchone()
    record=dict(d,active=successor is None,superseded_by=successor['id'] if successor else None)
    source=dict(row);source.update(citation_id='S1',authority='user_decision',verification=d['verification'],current=True,historical=False,partial_source=False,decisions=[record],has_superseded_decisions=successor is not None)
    return dict(d),source
def _active_decisions(conn,project_id):
    return conn.execute('''SELECT d.*,v.metadata_json FROM decisions d JOIN source_versions v ON v.id=d.source_version_id JOIN passages p ON p.id=d.passage_id JOIN source_heads h ON h.source_id=(SELECT source_id FROM source_versions WHERE id=d.source_version_id) AND h.source_version_id=d.source_version_id WHERE d.project_id IS ? AND d.origin='explicit' AND p.role='user' AND (d.valid_until IS NULL OR datetime(d.valid_until)>datetime('now')) AND NOT EXISTS(SELECT 1 FROM decisions newer WHERE newer.supersedes_id=d.id)''',(project_id,)).fetchall()
def _stored_alias(row):
    metadata=json.loads(row['metadata_json'])
    if metadata.get('kind')!='deliberate_user_memory' or metadata.get('operation')!='alias':return None
    name=metadata.get('alias');target=metadata.get('target')
    if isinstance(name,str) and isinstance(target,str) and _phrase(name) and _phrase(target):return name,target
    return None
def _correction_target(conn,parsed,project_id):
    subject=_subject(parsed['subject']);old=_normal(parsed.get('old',''));matches=[]
    for row in _active_decisions(conn,project_id):
        if parsed['operation']=='alias':
            alias=_stored_alias(row)
            if alias and _normal(alias[0])==_normal(parsed['subject']):matches.append(dict(row))
            continue
        text=row['text'];earlier=CORRECTION.match(text.strip())
        declaration=(earlier['subject'],earlier['new'].strip().rstrip('.!')) if earlier else _declaration(text)
        supported=bool(declaration and _subject(declaration[0])==subject and (not old or _normal(declaration[1])==old))
        if supported:matches.append(dict(row))
    return matches
def _handle_memory_request(question,history=None,scope=None,database_path=None,request_id=None,cancel_event=None):
    parsed=parse_memory_request(question,history)
    if parsed is None:return None
    if parsed['operation']=='clarify':return _done(parsed['answer'],clarification=True,memory_operation='clarify')
    scope=scope or {}
    if scope.get('date_from') or scope.get('date_to'):return _done('Clear the historical date filters before saving or correcting current memory.',clarification=True,memory_operation='clarify')
    if cancel_event is not None and cancel_event.is_set():return _done('',cancelled=True,memory_operation='cancelled')
    path=confined_path(database_path or ROOT/'data/memory.sqlite');identity=str(request_id or uuid.uuid4())
    if len(identity)>200:raise ValueError('Memory request identity is too long')
    uri='kvasir-conversation:'+quote(identity,safe='');project_id=scope.get('project_id');claim=parsed['claim'];original=str(question).strip()
    if len(claim)>1200 or len(original)>1200:return _done('Please state one memory in 1,200 characters or fewer.',clarification=True,memory_operation='clarify')
    decision_id=None;repeated=False;old_id=None
    with Database(path) as db:
        with db.transaction() as conn:
            existing=conn.execute('''SELECT d.id,d.text,d.project_id FROM decisions d JOIN source_versions v ON v.id=d.source_version_id JOIN sources s ON s.id=v.source_id WHERE s.uri=? AND d.origin='explicit' ORDER BY d.created_at LIMIT 1''',(uri,)).fetchone()
            if existing:
                if existing['text']!=claim or existing['project_id']!=project_id:raise ValueError('Memory request identity was reused for different content or scope')
                decision_id=existing['id'];repeated=True
            else:
                if parsed['operation'] in ('explicit_correction','natural_correction','alias'):
                    matches=_correction_target(conn,parsed,project_id)
                    if not matches and parsed['operation']=='natural_correction':
                        return _done('I’ll use that correction here. I couldn’t match it to a saved decision. To save it for later, start with “Remember that”.',memory_operation='context_only',status_text='Clarification kept in this chat')
                    if len(matches)>1 or not matches and parsed['operation']=='explicit_correction':
                        return _done('I can’t identify one saved decision to update in this scope. Which decision should I change?',clarification=True,memory_operation='clarify')
                    if matches:old_id=matches[0]['id']
                if cancel_event is not None and cancel_event.is_set():return _done('',cancelled=True,memory_operation='cancelled')
                now=utc_now()
                imported=import_chat(db,ChatInput(external_id='deliberate-'+identity,title='Deliberate user memory',provider='kvasir',project_id=project_id,source_uri=uri,updated_at=now,messages=[dict(id=identity,role='user',text=original,created_at=now)],metadata=dict(kind='deliberate_user_memory',operation=parsed['operation'],alias=parsed.get('subject') if parsed['operation']=='alias' else None,target=parsed.get('target'))))
                passage=conn.execute('SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal LIMIT 1',(imported['source_version_id'],)).fetchone()
                result=save_memory(db,claim,title='Deliberate user memory',project_id=project_id,passage_id=passage['id'],role='user',origin='explicit',verification='source_checked',evidence='Exact reviewed user command: '+original,verified_at=utc_now(),supersedes_id=old_id)
                decision_id=result['decision_id'];checked,source=_source(conn,decision_id)
                if checked['text']!=claim or source['text']!=original or source['role']!='user':raise RuntimeError('Memory transaction readback did not match original user input')
                if cancel_event is not None and cancel_event.is_set():raise _MemoryCancelled()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;checked,source=_source(conn,decision_id)
        if checked['text']!=claim or checked['origin']!='explicit' or source['project_id']!=project_id:raise RuntimeError('Memory may have been saved, but persisted readback verification failed')
        if old_id and checked['supersedes_id']!=old_id:raise RuntimeError('Memory may have been saved, but correction link readback failed')
    answer=('That request was already saved' if repeated else 'Updated the saved decision and preserved its earlier version' if old_id else 'Saved your stated fact')+'. [S1]'
    if parsed['operation']=='alias' and not repeated:
        answer=f'I’ll remember that “{parsed["subject"]}” means “{parsed["target"]}”. [S1]'
    if repeated and source.get('has_superseded_decisions'):answer='That request was already saved; its record has since been replaced. [S1]'
    return _done(answer,[source],memory_operation=parsed['operation'],memory_result=dict(decision_id=decision_id,passage_id=source['passage_id'],supersedes_id=checked['supersedes_id'],readback_verified=True,already_saved=repeated))
def resolve_alias(question,scope,database_path=None):
    if scope.get('date_from') or scope.get('date_to') or scope.get('category','All memories')!='All memories':return None
    path=confined_path(database_path or ROOT/'data/memory.sqlite')
    if not path.is_file():return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        matches=[]
        for row in _active_decisions(conn,scope.get('project_id')):
            match=_stored_alias(row)
            if match and _mentions(question,match[0]):matches.append((match,row['id']))
        if len(matches)!=1:return None
        match,identity=matches[0]
        return match[0],match[1],_source(conn,identity)[1]
class _MemoryCancelled(RuntimeError):pass
def handle_memory_request(*args,**kwargs):
    try:return _handle_memory_request(*args,**kwargs)
    except _MemoryCancelled:return _done('',cancelled=True,memory_operation='cancelled')
