"""Bounded task context from original chat evidence and current working memory.

This module is read-only unless observable activity recording is requested. It
never treats a match, a model classification, or a brief as independently true.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
import os
import re
from uuid import uuid4
from .models import confined_path, utc_now
from .working_memory_resolution import resolve_working_memory

STOP=set('a an the and or of to in on for with from at by as i we my our you your it this that these those what which who where when why how did do does have has had was were is are be been can could should would will about me us tell said say ask asked please some any all before after want wanted need know kvasir memory chat chats conversation conversations project instruction instruct covered problem point'.split())
ALIASES={'decide':'choice','decided':'choice','decision':'choice','choose':'choice','chose':'choice','pick':'choice',
 'clarify':'correct','clarified':'correct','clarification':'correct','correction':'correct',
 'connect':'connect','connection':'connect','connector':'connect','connecting':'connect','connected':'connect',
 'sync':'sync','synchronise':'sync','synchronize':'sync','synchronization':'sync','synchronisation':'sync',
 'history':'history','historical':'history','regular':'regular','automatically':'automatic','automatic':'automatic',
 'relocate':'location','relocation':'location','live':'location','location':'location',
 'stop':'stop','stopped':'stop','stopping':'stop','resume':'resume','resuming':'resume'}
MONTHS={name.lower():i for i,name in enumerate(('January','February','March','April','May','June','July','August','September','October','November','December'),1)}
POLICY='Source-backed candidates, not established answers. Respect source role, current correction state, conflicts, dates and partial coverage. Read original passages before uncertain reuse. Assistant reports and suggestions never prove user adoption.'

def _term(word):
    word=word.casefold()
    if word in ALIASES:return ALIASES[word]
    if len(word)>5 and word.endswith('ing'):word=word[:-3]
    elif len(word)>4 and word.endswith('ed'):word=word[:-2]
    elif len(word)>4 and word.endswith('s'):word=word[:-1]
    if len(word)>3 and word.endswith('e'):word=word[:-1]
    return word

def _terms(text):
    return {_term(w) for w in re.findall(r'[a-z0-9]+',str(text).casefold()) if len(w)>2 and w not in STOP}

def _size(packet):return len(json.dumps(packet,ensure_ascii=False,default=str))

def _project(db,project):
    if project is None:return None
    if not isinstance(project,str) or not project.strip():raise ValueError('project_id must be nonblank')
    rows=db.conn.execute('SELECT id FROM projects WHERE id=? OR name=?',(project,project)).fetchall()
    ids={r[0] for r in rows}
    if len(ids)!=1:raise ValueError('Project must identify exactly one existing project')
    return ids.pop()

def _table(db,name):
    return db.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None

def _source_rows(db,project_id,limit=10000):
    sql='''SELECT p.id AS passage_id,p.text,p.role,p.ordinal,p.created_at,
        p.source_version_id,v.source_id,v.source_updated_at,v.metadata_json,
        s.uri AS source_uri,s.kind AS source_kind,c.id AS chat_id,c.project_id,c.title,
        pr.name AS project_name FROM passages p JOIN source_heads h ON h.source_version_id=p.source_version_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        LEFT JOIN chats c ON c.id=s.chat_id LEFT JOIN projects pr ON pr.id=c.project_id
        WHERE p.role NOT IN ('system','tool')'''
    params=[]
    if project_id is not None:sql+=' AND c.project_id=?';params.append(project_id)
    sql+=' ORDER BY v.retrieved_at DESC,p.ordinal LIMIT ?'
    rows=[dict(r) for r in db.conn.execute(sql,params+[limit+1])]
    return rows[:limit],len(rows)>limit

def _excerpt(text,terms,maximum=900):
    if len(text)<=maximum:return text,False
    matches=[m.start() for m in re.finditer(r'[a-z0-9]+',text,re.I) if _term(m.group()) in terms]
    start=max(0,(matches[0] if matches else 0)-100)
    return text[start:start+maximum],True

def _source(row,terms):
    text,truncated=_excerpt(row['text'],terms)
    try:meta=json.loads(row.get('metadata_json') or '{}')
    except (ValueError,TypeError):meta={}
    return {k:row.get(k) for k in ('passage_id','source_version_id','source_id','source_uri','source_kind','project_id','project_name','title','role','created_at','chat_id')} | dict(
        text=text,text_truncated=truncated,current=True,partial_source=bool(meta.get('partial',False)),
        authority=({'user':'user_statement','assistant':'assistant_statement'}.get(row.get('role'),'external_claim') if row.get('source_kind')=='chat' else 'external_claim'),
        verification='unverified',read_source_id=row['passage_id'],conversation_deferred=True)

def _archive_sources(rows,packet,terms):
    """Rehydrate existing retrieval IDs only from current, scoped database rows."""
    if not isinstance(packet,dict):return []
    current={r['passage_id']:r for r in rows};selected=[];seen=set();visited=set()
    def visit(value,depth=0):
        if depth>8 or len(selected)>=2 or len(visited)>500:return
        if isinstance(value,(dict,list)):
            identity=id(value)
            if identity in visited:return
            visited.add(identity)
        if isinstance(value,dict):
            pid=value.get('passage_id')
            if isinstance(pid,str) and pid in current and pid not in seen:
                seen.add(pid);source=_source(current[pid],terms)
                source['retrieval_origin']='existing_archive'
                selected.append(source)
            for child in value.values():visit(child,depth+1)
        elif isinstance(value,list):
            for child in value:visit(child,depth+1)
    visit(packet)
    return selected


def _rank_sources(rows,query,archive_packet=None):
    terms=_terms(query)
    if not terms and not archive_packet:return []
    by_source=defaultdict(list)
    for row in rows:by_source[row['source_id']].append(row)
    source_terms={sid:set().union(*(_terms(r['text']) for r in group)) | _terms(group[0].get('title','')) for sid,group in by_source.items()}
    df=Counter(t for ts in source_terms.values() for t in ts)
    weights={t:1+math.log((1+len(by_source))/(1+df[t])) for t in terms}
    def overlap(ts):return sum(weights[t] for t in terms & ts)
    date_match=re.search(r'\b('+'|'.join(MONTHS)+r')\s+(\d{1,2})\b',query,re.I)
    monthday=('%02d-%02d'%(MONTHS[date_match[1].lower()],int(date_match[2]))) if date_match else None
    intent='change' if re.search(r'\b(?:clarif|chang|correct|updat)',query,re.I) else 'reason' if re.search(r'\bwhy\b',query,re.I) else 'resume' if re.search(r'\b(?:stop|resume|left off|unfinished)\b',query,re.I) else 'decision' if re.search(r'\b(?:decid|choos|instruct|prefer)',query,re.I) else 'general'
    source_scores={sid:overlap(ts)+.5*overlap(_terms(by_source[sid][0].get('title',''))) for sid,ts in source_terms.items()}
    if monthday:
        for sid,group in by_source.items():
            if any(monthday in str(r.get('created_at','')) for r in group):source_scores[sid]+=4
    eligible={sid for sid,score in sorted(source_scores.items(),key=lambda x:x[1],reverse=True)[:12] if score>0}
    ranked=[]
    for sid in eligible:
        group=sorted(by_source[sid],key=lambda r:r['ordinal']);local=[overlap(_terms(r['text'])) for r in group]
        for i,row in enumerate(group):
            own=local[i];near=max(local[max(0,i-2):i+3] or [0])
            text=row['text'];score=own*2.5+source_scores[sid]*.45+near*.3
            from .decision_resolution import _direct
            direct=_direct(dict(row,text=row['text'])) and row['source_kind']=='chat'
            if direct:score+=3
            if direct and intent in {'decision','change','reason'}:score+=10
            if direct and intent in {'change','reason'} and re.search(r'^(?:no\b|actually\b|correction\b|nvm\b)|\b(?:whole point|because|instead)\b',text,re.I):score+=15
            if row['source_kind']!='chat':score*=.65
            if re.search(r'Generate \d+ to \d+ hyperpersonalized suggestions',row.get('title',''),re.I):score-=30
            if intent=='change' and row['role']=='user' and re.search(r'^(?:no\b|actually\b|correction\b)|\b(?:whole point|instead|change .{0,50} from)\b',text,re.I):score+=6
            if intent=='reason' and re.search(r'\b(?:because|whole point|nvm|cannot|can.t|insufficient)\b',text,re.I):score+=5 if row['role']=='user' else 1
            if intent=='resume' and re.search(r'\b(?:unfinished|blocked|pending|remaining|resume|stopped|not yet|setup unfinished)\b',text,re.I):score+=5
            if intent=='decision' and row['role']=='user' and re.search(r'\b(?:only when|prefer|decid|choose|must|want|relocate|make sure|never)\b',text,re.I):score+=3
            if monthday and monthday in str(row.get('created_at','')):score+=5
            # A wholly unrelated sentence is only a lead when its chat context matches.
            if own==0 and near==0:continue
            if re.search(r'\b(?:synthetic|test data|not a real project requirement)\b',text,re.I):score-=8
            ranked.append((score,row))
    ranked.sort(key=lambda x:(-x[0],x[1]['source_id'],x[1]['ordinal']))
    canonical={};equivalent=defaultdict(list)
    def quality(row):
        try:meta=json.loads(row.get('metadata_json') or '{}')
        except (ValueError,TypeError):meta={}
        return (not bool(meta.get('text_turn_pagination_complete')),meta.get('format')=='lifecycle-hook-v1',str(row.get('created_at') or '9999'))
    for row in rows:
        key=(row['source_uri'],row['role'],' '.join(row['text'].casefold().split()))
        equivalent[key].append(row)
        if key not in canonical or quality(row)<quality(canonical[key]):canonical[key]=row
    output=[];seen=set();per_source=Counter()
    for score,row in ranked:
        key=(row['source_uri'],row['role'],' '.join(row['text'].casefold().split()))
        row=canonical[key]
        signature=(row['role'],' '.join(row['text'].casefold().split()))
        if signature in seen or per_source[row['source_id']]>=2:continue
        seen.add(signature);per_source[row['source_id']]+=1
        source=_source(row,terms)
        aliases=[x['passage_id'] for x in equivalent[key] if x['passage_id']!=row['passage_id']]
        if aliases:source['equivalent_passage_ids']=sorted(set(aliases));source['equivalence_basis']='same source URI, speaker and normalized original text; duplicate capture, not independent corroboration'
        output.append(source)
        if len(output)>=6:break
    legacy=_archive_sources(rows,archive_packet,terms)
    if legacy:
        # Keep one previous hybrid hit and one newly located original before trimming.
        ordered=legacy[:1]+output[:1]+legacy[1:]+output[1:]
        fused=[];seen=set()
        for source in ordered:
            key=(source['source_uri'],source['role'],' '.join(source['text'].casefold().split()))
            if key in seen:continue
            seen.add(key);fused.append(source)
            if len(fused)>=6:break
        return fused
    return output

class ActivityRecorder:
    """Observable retrieval stages only; no hidden reasoning or invented tool runs."""
    def __init__(self,query,project_id,origin='codex',enabled=False):
        self.enabled=enabled;self.packet=dict(request_id=str(uuid4()),project_id=project_id,
            query=query[:300],origin=origin,observed_at=utc_now(),events=[],sources=[])
    def stage(self,stage,text,sources=(),activation_trace=None):
        self.packet['observed_at']=utc_now()
        self.packet['events'].append(dict(stage=stage,text=text[:300],source_ids=[s['passage_id'] for s in sources if s.get('passage_id')],observed_at=utc_now()))
        self.packet['events']=self.packet['events'][-12:]
        if sources:self.packet['sources']=list(sources)[:6]
        if activation_trace is not None:self.packet['activation_trace']=list(activation_trace)[:6]
        if self.enabled:self.write()
    def write(self):
        path=confined_path('data/working-memory/latest-activity.json');path.parent.mkdir(parents=True,exist_ok=True)
        stage=path.with_name('.activity-'+uuid4().hex+'.tmp')
        try:
            stage.write_text(json.dumps(self.packet,ensure_ascii=False),encoding='utf-8');os.replace(stage,path)
        finally:
            if stage.exists():stage.unlink()

def _memories(db,project_id,query):
    if not _table(db,'working_memory_records'):return [],{},dict(available=False)
    sql='''SELECT w.*,s.kind AS source_kind,1 AS current FROM working_memory_records w JOIN sources s ON s.id=w.source_id
        JOIN source_heads h ON h.source_version_id=w.source_version_id WHERE 1=1''';params=[]
    if project_id is not None:sql+=' AND w.project_id=?';params.append(project_id)
    sql+=' ORDER BY COALESCE(w.source_created_at,w.created_at) DESC,w.ordinal DESC LIMIT 2001'
    rows=[dict(r) for r in db.conn.execute(sql,params)];truncated=len(rows)>2000
    resolution=resolve_working_memory(rows[:2000],project_id=project_id)
    terms=_terms(query)
    candidates=resolution['current']+resolution['reports']+resolution['proposals']
    if project_id is None:candidates=[r for r in candidates if terms&_terms(r['text'])]
    candidates.sort(key=lambda r:(len(terms&_terms(r['text'])),r['authority']=='user_statement',r['kind'] in {'preference','constraint'},r.get('source_created_at') or ''),reverse=True)
    if re.fullmatch(r'(?:usage reset\s*)?(?:keep working|continue|go on|resume|carry on|restart working|keep going|continue working)[.! ]*',query.strip(),re.I):
        candidates.sort(key=lambda r:(r['kind'] in {'unfinished_work','blocker','outcome'},r.get('source_created_at') or ''),reverse=True)
    selected=[];seen=set()
    for row in candidates:
        key=(row['project_id'],row['speaker'],row['kind'],' '.join(row['quote'].casefold().split()))
        if key in seen:continue
        seen.add(key)
        text=row['text'][:450]
        selected.append({k:row.get(k) for k in ('id','project_id','kind','passage_id','source_id','source_version_id','source_uri','source_created_at','authority','verification','resolution')} | dict(text=text,text_truncated=len(text)!=len(row['text']),role=row['speaker'],read_source_id=row['passage_id']))
        if len(selected)>=4:break
    return selected,resolution,dict(available=True,records_scanned=min(len(rows),2000),records_truncated=truncated)

def _compact_brief(packet):
    if not packet:return None
    result={k:packet[k] for k in ('project_id','project_name') if k in packet}
    result['sections']={}
    sections=packet.get('sections',{})
    if isinstance(sections,dict):
        for key in ('goal','next_steps','active_decisions','preferences','constraints','blockers'):
            entries=sections.get(key,[])
            if isinstance(entries,dict):entries=entries.get('entries',entries.get('items',[]))
            if not isinstance(entries,list):continue
            clipped=[]
            for e in entries[:1]:
                if not isinstance(e,dict):continue
                value={k:e[k] for k in ('text','authority','verification','passage_id','source_ids','source_id','source_version_id') if k in e}
                if 'text' in value and len(value['text'])>140:value['text']=value['text'][:140];value['text_truncated']=True
                if value:clipped.append(value)
            if clipped:result['sections'][key]=clipped
            if len(result['sections'])>=2:break
    return result

def build_task_context(db,query,project_id=None,max_context_chars=6000,*,archive_packet=None,record_activity=False,origin='codex',diagnostics=None):
    """Read-only bounded packet. Activity recording is explicit and independent."""
    if not isinstance(query,str) or not query.strip():raise ValueError('query must be nonblank')
    if type(max_context_chars) is not int or not 1000<=max_context_chars<=100000:raise ValueError('max_context_chars must be 1000..100000')
    project_id=_project(db,project_id);activity=ActivityRecorder(query,project_id,origin,record_activity)
    activity.stage('search','Looking for original chats and current project memory')
    rows,scan_truncated=_source_rows(db,project_id)
    control_resume=bool(re.fullmatch(r'(?:usage reset\s*)?(?:keep working|continue|go on|resume|carry on|restart working|keep going|continue working)[.! ]*',query.strip(),re.I))
    evidence=[] if control_resume else _rank_sources(rows,query,archive_packet)
    activity.stage('recalled',str(len(evidence))+' relevant original passages selected',evidence)
    memories,resolution,coverage=_memories(db,project_id,query)
    states=defaultdict(list)
    for r in resolution.get('records',[]):
        state=r.get('resolution',{}).get('status')
        if state and state not in {'proposal','report'}:
            states[r['passage_id']].append(dict(status=state,quote=r.get('quote','')[:250],superseded_by=r.get('resolution',{}).get('superseded_by',[])))
    for source in evidence:
        if source['passage_id'] in states:source['working_memory_states']=states[source['passage_id']][:4]
    by_record={r['id']:r for r in resolution.get('records',[])}
    for source in evidence:
        old=[r for r in source.get('working_memory_states',[]) if r['status']=='superseded']
        if old:
            source['has_superseded_decisions']=True
            source['memory_state']='historical_choice' if len(old)==len(source['working_memory_states']) else 'contains_superseded_choice'
            source['superseded_by_passage_ids']=sorted({by_record[k]['passage_id'] for r in old for k in r.get('superseded_by',[]) if k in by_record})
    brief=None;brief_error=None
    if project_id:
        try:
            from .working_memory_brief import build_project_brief
            brief=_compact_brief(build_project_brief(db,project_id,max_chars=2200,persist=False))
        except (ImportError,ValueError) as exc:brief_error=type(exc).__name__+': '+str(exc)[:160]
    activity.stage('brief','Loaded current project brief and checked explicit corrections' if brief else 'Project brief not available; original evidence retained')
    association=dict(evidence=[],activation_trace=[],coverage={})
    if not control_resume:
        from .neural_recall import recall_associations
        association=recall_associations(db,query,project_id,seed_passage_ids=[e['passage_id'] for e in evidence[:2]],limit=3)
    source_uris={r['passage_id']:r.get('source_uri') for r in evidence+association['evidence']}
    traces=[]
    for raw in association['activation_trace'][:6]:
        trace=dict(raw)
        trace['seed_source_uri']=source_uris.get(trace.get('seed_passage_id'))
        trace['associated_source_uri']=source_uris.get(trace.get('associated_passage_id'))
        traces.append(trace)
    if diagnostics is not None:
        diagnostics['activation_trace']=traces
        diagnostics['associations']=association['coverage']
    selected_ids={e['passage_id'] for e in evidence[:3]}
    related=[]
    for source in association['evidence']:
        if source['passage_id'] in selected_ids:continue
        keep=('passage_id','source_id','source_version_id','source_uri','source_kind','chat_id','project_id','role','authority','verification','created_at','current','partial_source','association_concept_id','association_concept')
        item={k:source[k] for k in keep if k in source}
        quote=source.get('association_path',[{}])[-1].get('quote','')
        start=max(0,source['text'].find(quote)-40) if quote else 0
        item.update(text=source['text'][start:start+300],text_truncated=len(source['text'])>300,read_source_id=source['passage_id'],retrieval_origin='recorded_association')
        related.append(item)
        break
    if traces:activity.stage('associations','Followed '+str(len(traces))+' recorded memory connections',evidence[:2]+related,activation_trace=traces)
    # A project can contain unrelated open conflicts. Carry only query-relevant
    # conflicts in task context; the complete project brief retains all of them.
    selected_records={m.get('id') for m in memories}
    query_terms=_terms(query)
    relevant_conflicts=[c for c in resolution.get('conflicts',[]) if selected_records.intersection(c.get('record_ids',[])) or query_terms&_terms(c.get('subject',''))]

    packet=dict(version=1,query=query[:300],project_id=project_id,status='context_found' if evidence or memories else 'no_supported_context',
        evidence_state='assessment_required',evidence=evidence[:3],memories=memories,project_brief=brief,
        corrections=resolution.get('links',[])[:3],conflicts=relevant_conflicts[:2],
        unresolved_corrections=resolution.get('unresolved_corrections',[])[:2],
        coverage=coverage|dict(source_passages_scanned=len(rows),source_scan_truncated=scan_truncated,brief_error=brief_error),
        omitted_count=0,policy=POLICY,context_chars=0)
    packet['coverage']['associations']=association['coverage']
    # Trim whole records and disclose clipping. Evidence is preferred to summaries.
    while _size(packet)>max_context_chars-16:
        packet['omitted_count']+=1
        if len(packet['memories'])>2:packet['memories'].pop()
        elif len(packet['evidence'])>2:packet['evidence'].pop()
        elif len(packet['memories'])>1:packet['memories'].pop()
        elif len(packet['evidence'])>1:packet['evidence'].pop()
        elif packet['project_brief'] is not None:packet['project_brief']=None
        elif len(packet['memories'])>1:packet['memories'].pop()
        elif len(packet['evidence'])>2:packet['evidence'].pop()
        elif packet['memories']:packet['memories'].pop()
        elif len(packet['evidence'])>1:packet['evidence'].pop()
        elif packet['corrections']:packet['corrections'].pop()
        elif packet['unresolved_corrections']:packet['unresolved_corrections'].pop()
        elif packet['conflicts']:packet['conflicts'].pop()
        elif packet['evidence']:
            e=packet['evidence'][0]
            if len(e['text'])>100:e['text']=e['text'][:max(100,len(e['text'])-200)];e['text_truncated']=True
            else:packet['evidence']=[]
        else:
            packet['policy']='Read original sources; candidates are unverified.';packet['query']=packet['query'][:100]
            if _size(packet)>max_context_chars:raise ValueError('Budget too small for context metadata')
    # Add a compact associated original without displacing direct evidence or
    # the project brief. Only redundant memory candidates are removed to fit.
    for item in related:
        packet['evidence'].append(item)
        while _size(packet)>max_context_chars-16 and len(packet['memories'])>1:
            packet['memories'].pop();packet['omitted_count']+=1
        if _size(packet)>max_context_chars-16:
            packet['evidence'].pop();packet['coverage']['association_context_omitted']=True
        break
    for _ in range(3):packet['context_chars']=_size(packet)
    activity.stage('ready','Context ready: '+str(len(packet['evidence']))+' original passages; '+str(len(packet['memories']))+' current memory candidates',packet['evidence'])
    return packet

def attach_task_context(db,packet,query,project_id=None,*,max_context_chars=6000,record_activity=False,origin='codex'):
    """Attach without exceeding the entire serialized hook payload budget."""
    import copy
    result=copy.deepcopy(packet)
    # Structured context replaces redundant old retrieval payload when both cannot fit.
    context=build_task_context(db,query,project_id,max_context_chars=max_context_chars,archive_packet=packet,record_activity=record_activity,origin=origin)
    remaining=max_context_chars-_size(result)-30
    if remaining>=1000:
        context=build_task_context(db,query,project_id,max_context_chars=remaining,archive_packet=packet)
        result['working_memory']=context
        result['context_chars']=_size(result)
        if _size(result)<=max_context_chars:return result
    context['archive_retrieval']=dict(status=packet.get('status'),retrieval=packet.get('retrieval'),limitations=packet.get('limitations',[]))
    for key in ('changing_topic','max_age_days'):
        if key in packet:context[key]=packet[key]
    context['limitations']=list(dict.fromkeys(list(packet.get('limitations') or [])+['archive_payload_compacted']))
    while _size(context)>max_context_chars-16:
        if context['memories']:context['memories'].pop()
        elif len(context['evidence'])>1:context['evidence'].pop()
        elif context.get('archive_retrieval'):context.pop('archive_retrieval')
        elif context.get('project_brief') is not None:context['project_brief']=None
        elif context.get('corrections'):context['corrections'].pop()
        elif context.get('conflicts'):context['conflicts'].pop()
        elif context.get('unresolved_corrections'):context['unresolved_corrections'].pop()
        elif context.get('evidence'):
            e=context['evidence'][0]
            if len(e['text'])>100:e['text']=e['text'][:max(100,len(e['text'])-200)];e['text_truncated']=True
            else:context['evidence']=[]
        else:raise ValueError('Budget too small for preserved task policy metadata')
    for _ in range(3):context['context_chars']=_size(context)
    return context