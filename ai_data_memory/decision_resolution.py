"""Read-only decision state and exact referential-selection context."""
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
import json,re,sqlite3
from datetime import datetime,timezone
_HISTORY=re.compile(r'\b(previous|earlier|before|history|historical|considered|used to|originally|past choices)\b',re.I)
_REPORT=re.compile(r'(^\s*(?:>|\x60{3}|\d+[.)])|\b(for example|this was the response|should answer|would be|acknowledged|assistant said|response title)\b)',re.I|re.M)
_REFERENT=re.compile(r'\b(?:use|choose|pick|select|keep|prefer|go\s+with)\s+(?:this|that|these|those|the\s+(?:first|second|third|last|former|latter)\s+(?:one|option|version))\b',re.I)
_SKIP={'the','a','an','my','our','for','project','correction','actually','please','now','from','to'}
_PRONOUNS={'it','this','that','these','those','one','choice','option'}
def _norm(value):return ' '.join(re.findall(r'[^\W_]+',('' if value is None else str(value)).casefold()))
def _subject(value):
    words=[w for w in _norm(value).split() if w not in _SKIP];return ' '.join(words) if words and not set(words)<=_PRONOUNS else ''
def _direct(item):
    text=str(item.get('text','')).strip()
    return (not item.get('context_only') and item.get('role')=='user' and item.get('source_kind','chat')=='chat' and item.get('answer_eligible') is not False and 0<len(text)<=1200 and not _REPORT.search(text) and not re.match(r'^(?:what|why|how|where|which|can you|could you|would you)\b',text,re.I))
def _in_scope(item,project_id,date_from,date_to):
    if project_id is not None and item.get('project_id')!=project_id:return False
    if not date_from and not date_to:return True
    from desktop_search import date_bounds
    from .evidence_selection import scope_candidates
    lower,upper=date_bounds(date_from,date_to)
    return bool(scope_candidates([item],project_id,lower,upper))
def is_referential_selection(item):
    if not _direct(item):return False
    text=str(item.get('text',''));match=_REFERENT.search(text)
    if not match:return False
    tail=text[match.end():].lstrip()
    following=re.match(r'([a-z]+)',tail,re.I)
    # A named new attachment/object (use this mp3 file) is not acceptance
    # of the preceding assistant sample.
    if following and following[1].casefold() not in {'one','voice','version','option','now','please','and','for','as','then'}:return False
    return not re.search(r"\b(might|would|could|may|consider|considering|not|never|don't|do not)\b",text[max(0,match.start()-45):match.start()],re.I)
def _stamp(item):
    try:
        value=datetime.fromisoformat(str(item.get('created_at','')).replace('Z','+00:00'));return value.astimezone(timezone.utc) if value.tzinfo else None
    except (ValueError,TypeError):return None
def _before(old,new):
    a,b=_stamp(old),_stamp(new)
    if a is not None and b is not None and a!=b:return a<b
    if old.get('source_version_id')==new.get('source_version_id'):
        def ordinal(x):
            locator=x.get('locator') or {};return x.get('ordinal',locator.get('message_index') if isinstance(locator,dict) else None)
        a,b=ordinal(old),ordinal(new);return isinstance(a,int) and isinstance(b,int) and a<b
    return False
def _declaration(text):
    text=str(text).strip().rstrip('.!')
    match=re.match(r'^(?:I\s+)?(?:use|choose|pick|select|prefer)\s+(.+?)\s+(?:as|for)\s+(.+)$',text,re.I)
    if match:return _subject(match[2]),_norm(match[1])
    match=re.match(r'^(.+?)\s+(?:is|shall be)\s+(.+)$',text,re.I)
    if match:return _subject(match[1]),_norm(match[2])
    return None
def _correction(text):
    text=str(text).strip().rstrip('.!')
    match=re.search(r'\b(?:change|switch|update)\s+(.+?)\s+from\s+(.+?)\s+to\s+([^.!?\n]+)',text,re.I)
    if match:
        subject=_subject(match[1]);old,new=_norm(match[2]),_norm(match[3]);return (subject,old,new,match.group(0)) if subject and old and new and old!=new else None
    match=re.search(r'(.+?)\s+(?:is\s+)?now\s+([^,;.!?\n]+)[,;]?\s+(?:replacing|instead of)\s+([^.!?\n]+)',text,re.I)
    if match:
        subject=_subject(match[1]);old,new=_norm(match[3]),_norm(match[2]);return (subject,old,new,match.group(0)) if subject and old and new and old!=new else None
    return None
def resolve_decisions(question,items,*,project_id=None,date_from='',date_to=''):
    mode='history' if _HISTORY.search(question) else 'current'
    output=[dict(x) for x in items if isinstance(x,dict) and _in_scope(x,project_id,date_from,date_to)]
    links=[];claims={};records={}
    for index,item in enumerate(output):
        state='context_only' if item.get('context_only') else 'assistant_or_external_statement'
        if _direct(item):state='explicit_selection' if is_referential_selection(item) else 'unstructured_user_statement'
        explicit=[d for d in item.get('decisions',[]) if isinstance(d,dict) and d.get('origin')=='explicit' and item.get('role')=='user' and not item.get('context_only') and (item.get('source_kind','chat')=='chat' or item.get('authority')=='user_decision')]
        if explicit:
            state='recorded_current_candidate' if any(d.get('active') and not d.get('expired') and not d.get('superseded_by') for d in explicit) else 'recorded_historical'
            for decision in explicit:
                if decision.get('id'):records[decision['id']]=(index,decision)
        if item.get('current') is False:state='historical_source_revision'
        declaration=_declaration(item.get('text','')) if _direct(item) else None
        if declaration and declaration[0]:
            claims[index]=declaration
            if state=='unstructured_user_statement':state='direct_user_candidate'
        item['decision_resolution']=dict(mode=mode,status=state,basis='source role and recorded state; recency alone is not authority')
    for record_id,(index,decision) in records.items():
        old_id=decision.get('supersedes_id')
        if old_id not in records:continue
        old_index,old=records[old_id]
        if output[old_index].get('project_id')!=output[index].get('project_id'):continue
        if decision.get('expired') or output[index].get('current') is False:continue
        output[old_index]['decision_resolution']['status']='recorded_historical'
        links.append(dict(from_passage_id=output[index].get('passage_id'),to_passage_id=output[old_index].get('passage_id'),basis='recorded_explicit_supersedes',record_id=record_id,supersedes_id=old_id))
    for index,item in enumerate(output):
        correction=_correction(item.get('text','')) if _direct(item) else None
        if not correction or item.get('current') is False:continue
        subject,old_value,new_value,quote=correction
        matches=[other for other,(key,value) in claims.items() if other!=index and key==subject and value==old_value and output[other].get('project_id')==item.get('project_id') and _before(output[other],item)]
        if not matches:
            item['decision_resolution'].update(status='explicit_correction_unresolved',subject=subject,missing_previous_value=old_value);continue
        claims[index]=(subject,new_value);item['decision_resolution'].update(status='direct_user_candidate',subject=subject,value=new_value)
        for other in matches:
            output[other]['decision_resolution'].update(status='superseded_by_explicit_correction',subject=subject,value=old_value)
            links.append(dict(from_passage_id=item.get('passage_id'),to_passage_id=output[other].get('passage_id'),basis='explicit_from_to_text',evidence_quote=quote))
    grouped={}
    for index,(subject,value) in claims.items():
        if output[index]['decision_resolution']['status'] in ('recorded_historical','superseded_by_explicit_correction','historical_source_revision'):continue
        grouped.setdefault((output[index].get('project_id'),subject),[]).append((index,value))
    conflicts=[]
    for (project,subject),values in grouped.items():
        if len({value for _,value in values})<2:continue
        ids=[output[index].get('passage_id') for index,_ in values];conflicts.append(dict(project_id=project,subject=subject,passage_ids=ids))
        for index,_ in values:output[index]['decision_resolution'].update(status='unresolved_conflict',subject=subject)
    return output,dict(mode=mode,links=links,conflicts=conflicts,policy='Computed evidence annotations only; no durable writes or newest-wins rule.')
def _context_sources(item,database_path,max_context):
    from .search import BASE_SELECT,_result
    path=Path(database_path).resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('BEGIN');db=SimpleNamespace(conn=conn)
        anchor=conn.execute('SELECT ordinal,source_version_id FROM passages WHERE id=?',(item.get('passage_id'),)).fetchone()
        if anchor is None or anchor['source_version_id']!=item.get('source_version_id'):return []
        ids=[]
        try:
            row=conn.execute('SELECT context_passage_ids_json FROM embedding_prepared WHERE passage_id=? AND source_version_id=? ORDER BY created_at DESC LIMIT 1',(item['passage_id'],item['source_version_id'])).fetchone()
            if row:
                value=json.loads(row[0])
                if isinstance(value,list):ids=[v for v in value if isinstance(v,str)][-max_context:]
        except (sqlite3.OperationalError,ValueError,TypeError):pass
        rows=[]
        if ids:
            for identity in ids:
                row=conn.execute(BASE_SELECT+' WHERE p.id=? AND p.source_version_id=? AND p.ordinal<?',(identity,item['source_version_id'],anchor['ordinal'])).fetchone()
                if row is not None:rows.append(row)
        else:
            candidates=conn.execute(BASE_SELECT+' WHERE p.source_version_id=? AND p.ordinal<? ORDER BY p.ordinal DESC LIMIT 12',(item['source_version_id'],anchor['ordinal'])).fetchall();seen=set()
            for row in candidates:
                locator=json.loads(row['locator']) if row['locator'] else {};key=locator.get('message_index',row['id']) if isinstance(locator,dict) else row['id']
                if key in seen:continue
                seen.add(key);rows.append(row)
                if len(rows)>=max_context:break
        # A captured message may span several passage chunks. Recover its
        # exact sibling chunks rather than losing the beginning of a referent.
        complete={};messages=set()
        for row in rows:
            loc=json.loads(row['locator']) if row['locator'] else {}
            index=loc.get('message_index') if isinstance(loc,dict) else None
            key=(row['source_version_id'],index) if index is not None else row['id']
            if key in messages:continue
            messages.add(key)
            siblings=conn.execute(BASE_SELECT+" WHERE p.source_version_id=? AND json_extract(p.locator,'$.message_index')=? AND p.ordinal<? ORDER BY p.ordinal LIMIT 6",(item['source_version_id'],index,anchor['ordinal'])).fetchall() if index is not None else [row]
            for sibling in siblings:complete[sibling['id']]=sibling
        rows=sorted(complete.values(),key=lambda row:row['ordinal'])
        return [_result(db,row) for row in rows]
def expand_selection_context(items,database_path,*,project_id=None,date_from='',date_to='',max_context=2):
    output=[];seen={};bound=max(0,min(int(max_context),2))
    for original in items:
        if not isinstance(original,dict) or not _in_scope(original,project_id,date_from,date_to):continue
        item=dict(original)
        if is_referential_selection(item):
            contexts=_context_sources(item,database_path,bound) if bound else []
            contexts=[dict(c) for c in contexts if c.get('source_version_id')==item.get('source_version_id') and c.get('source_id')==item.get('source_id') and c.get('project_id')==item.get('project_id') and c.get('role') in ('user','assistant') and _in_scope(c,project_id,date_from,date_to)]
            item.update(selection_requires_context=True,selection_context_passage_ids=[c.get('passage_id') for c in contexts],selection_context_missing=not bool(contexts))
        else:contexts=[]
        identity=item.get('passage_id')
        if identity in seen:output[seen[identity]].update(item)
        else:seen[identity]=len(output);output.append(item)
        for context in contexts:
            identity=context.get('passage_id');context.update(context_only=True,provenance_relation='selection_context',selection_context_for=[item.get('passage_id')])
            if identity in seen:
                existing=output[seen[identity]];existing['selection_context_for']=list(dict.fromkeys(existing.get('selection_context_for',[])+context['selection_context_for']))
            else:seen[identity]=len(output);output.append(context)
    return output
