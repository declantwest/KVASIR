"""Sourced work reports and open loops; generated replies never verify themselves."""
import json
import re
from .models import stable_id, utc_now, ChatInput

VERSION='work-outcomes-v2'
CATEGORIES={'changed','completed','reported_check','failed','open','proposed'}
SCHEMA='''CREATE TABLE IF NOT EXISTS working_outcomes (
 id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),category TEXT NOT NULL,
 quote TEXT NOT NULL,speaker TEXT NOT NULL,authority TEXT NOT NULL,
 verification TEXT NOT NULL DEFAULT 'unverified',created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS working_outcome_evidence (
 outcome_id TEXT NOT NULL REFERENCES working_outcomes(id),passage_id TEXT NOT NULL REFERENCES passages(id),
 source_version_id TEXT NOT NULL REFERENCES source_versions(id),source_id TEXT NOT NULL REFERENCES sources(id),
 source_uri TEXT NOT NULL,source_created_at TEXT,quote TEXT NOT NULL,
 PRIMARY KEY(outcome_id,passage_id));
CREATE TABLE IF NOT EXISTS working_outcome_runs (
 source_version_id TEXT PRIMARY KEY REFERENCES source_versions(id),next_ordinal INTEGER NOT NULL,
 status TEXT NOT NULL,updated_at TEXT NOT NULL);'''

PROPOSAL=re.compile(r"\b(?:will|would|could|should|plan(?:ned)? to|intend to|recommend|suggest|propos\w*|want (?:you )?to|need (?:you )?to|please|let.s)\b",re.I)
NEGATED=re.compile(r"\b(?:not|never|hasn.t|haven.t|wasn.t|isn.t|unverified|unperformed|not yet)\b.{0,45}\b(?:completed|implemented|fixed|verified|passed|pass|run|succeeded|succeed|finished|changed|updated|created)\b|\b(?:completed|implemented|fixed|verified|passed|finished)\b.{0,18}\b(?:not|pending|unverified)\b",re.I)
OPEN=re.compile(r"\b(?:remaining|remains?|pending|unfinished|not yet|still need|blocked|waiting for|next step|TODO|unresolved)\b",re.I)
FAILED=re.compile(r"\b(?:failed|failure|fails|error|regression|couldn.t|cannot|doesn.t work|didn.t work)\b",re.I)
CHECK=re.compile(r"\b(?:tests?|checks?|suite|validation|smoke test|integrity)\b.{0,55}\b(?:passed|pass|failed|fail|ok|succeeded|verified)\b|\b(?:passed|verified)\b.{0,35}\b(?:tests?|checks?|suite|validation|integrity)\b",re.I)
DONE=re.compile(r"\b(?:implemented|completed|fixed|finished|created|delivered|resolved|saved|installed|connected)\b",re.I)
CHANGED=re.compile(r"\b(?:changed|updated|replaced|removed|added|migrated|switched|corrected)\b",re.I)
QUOTED=re.compile(r"^\s*(?:>|```)|\b(?:assistant said|according to|previous answer|quoted|for example|example response|should answer|would say)\b",re.I)
QUESTION=re.compile(r"^\s*(?:what|why|how|when|where|which|did (?:we|you|i)|have (?:we|you|i)|can (?:we|you|i)|could (?:we|you|i))\b",re.I)

CONDITIONAL=re.compile(r'\b(?:if|unless|assuming|provided that|hypothetical)\b',re.I)
NO_PASSES=re.compile(r'\b(?:no|zero|0|none of the)\s+(?:\w+\s+){0,3}(?:tests?|checks?)\b.{0,25}\b(?:passed|succeeded)\b',re.I)
NO_FAILURES=re.compile(r'\b(?:no|zero|0|none of the)\s+(?:\w+\s+){0,3}(?:tests?|checks?)\b.{0,25}\bfailed\b',re.I)

def ensure_schema(db):
    with db.transaction() as conn:
        for statement in SCHEMA.split(';'):
            if statement.strip():conn.execute(statement)
        for table in ('working_outcomes','working_outcome_runs'):
            if 'extractor' not in {r[1] for r in conn.execute('PRAGMA table_info('+table+')')}:
                conn.execute("ALTER TABLE "+table+" ADD COLUMN extractor TEXT NOT NULL DEFAULT 'work-outcomes-v1'")

def classify_work_report(text):
    """A report label is not a claim that execution or verification happened."""
    if not isinstance(text,str) or not text.strip() or len(text)>1200:return None
    if QUOTED.search(text) or QUESTION.search(text) or text.rstrip().endswith('?') or re.match(r'^\s*(?:did|have|has|can|could|would|should|is|are|was|were|will)\b',text,re.I):return None
    if CONDITIONAL.search(text):return None
    if NO_PASSES.search(text):return 'failed'
    if NO_FAILURES.search(text):return 'reported_check'
    # Proposals and negated completion must be handled before past-tense keywords.
    if NEGATED.search(text):return 'open'
    if PROPOSAL.search(text):return 'proposed' if DONE.search(text) or CHANGED.search(text) or OPEN.search(text) or re.search(r'\b(?:build|tests?|checks?|pass|fix|implement|verify|finish|add|create|connect)\b',text,re.I) else None
    if OPEN.search(text):return 'open'
    failure_text=re.sub(r'\bwithout\s+(?:any\s+)?(?:errors?|failures?)\b','',text,flags=re.I)
    if FAILED.search(failure_text):return 'failed'
    if CHECK.search(text):return 'reported_check'
    if CHANGED.search(text):return 'changed'
    if DONE.search(text):return 'completed'
    return None

def _passage(db,passage_id):
    row=db.conn.execute('''SELECT p.*,s.id AS source_id,s.uri AS source_uri,s.kind AS source_kind,
        c.project_id,v.source_updated_at,h.source_version_id AS current_version
        FROM passages p JOIN source_versions v ON v.id=p.source_version_id
        JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
        LEFT JOIN source_heads h ON h.source_id=s.id WHERE p.id=?''',(passage_id,)).fetchone()
    if row is None:raise ValueError('Original evidence passage does not exist')
    return dict(row)

def capture_work_outcome(db,passage_id,quote=None,category=None):
    """Capture only an exact original report; never caller-supplied authority."""
    p=_passage(db,passage_id)
    if p['role'] not in {'user','assistant','unknown'}:raise ValueError('System/tool instructions are not outcome evidence')
    if p['source_version_id']!=p['current_version']:return dict(status='historical_source',saved=False)
    quote=p['text'] if quote is None else quote
    if not isinstance(quote,str) or not 8<=len(quote)<=1200 or quote not in p['text']:raise ValueError('Outcome requires an exact source excerpt')
    inferred=classify_work_report(quote)
    if category is not None and (category not in CATEGORIES or category!=inferred):raise ValueError('Category must agree with conservative source classification')
    if inferred is None:return dict(status='not_a_work_report',saved=False)
    # Generated app replies are excluded from independent outcome ingestion.
    meta=db.conn.execute('SELECT metadata_json FROM source_versions WHERE id=?',(p['source_version_id'],)).fetchone()
    metadata=json.loads(meta[0]) if meta else {}
    if p['role']=='assistant' and metadata.get('generated_answer_not_independent'):
        return dict(status='generated_answer_excluded',saved=False)
    authority=('external_claim' if p['source_kind']!='chat' else 'user_statement' if p['role']=='user' else 'assistant_suggestion' if p['role']=='assistant' and inferred=='proposed' else 'assistant_report' if p['role']=='assistant' else 'external_claim')
    identity=stable_id('work-outcome-v2',p['project_id'] or '',p['source_id'],p['role'],inferred,' '.join(quote.casefold().split()))
    ensure_schema(db)
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO working_outcomes (id,project_id,category,quote,speaker,authority,verification,created_at,extractor) VALUES (?,?,?,?,?,?,?,?,?)',
                     (identity,p['project_id'],inferred,quote,p['role'],authority,'unverified',utc_now(),VERSION))
        added=conn.execute('INSERT OR IGNORE INTO working_outcome_evidence VALUES (?,?,?,?,?,?,?)',
                     (identity,p['id'],p['source_version_id'],p['source_id'],p['source_uri'],p['created_at'] or p['source_updated_at'],quote)).rowcount
        # Use the shared source-backed records so briefs and retrieval can consume
        # this work report without maintaining a second competing source of truth.
        from .working_memory import ensure_schema as ensure_memory, _validated
        ensure_memory(db)
        kind={'changed':'outcome','completed':'outcome','reported_check':'outcome','failed':'blocker','open':'unfinished_work','proposed':'unfinished_work'}[inferred]
        record=_validated(dict(passage_id=p['id'],kind=kind,quote=quote),{p['id']:p},VERSION)
        record['authority']=authority
        columns=tuple(record)
        conn.execute('INSERT OR IGNORE INTO working_memory_records ('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')',tuple(record.values()))
        if p['source_kind']!='chat':
            # Importers may establish source kind after initial chat-shaped
            # ingestion. Correct only these derived unverified classifications,
            # never curated knowledge or checked records.
            conn.execute("UPDATE working_memory_records SET authority='external_claim' WHERE id=? AND verification='unverified'",(record['id'],))
            conn.execute("UPDATE working_outcomes SET authority='external_claim' WHERE id=? AND verification='unverified'",(identity,))
    return dict(status='captured',saved=bool(added),outcome_id=identity,category=inferred,authority=authority,verification='unverified',passage_id=p['id'])

def capture_source_outcomes(db,source_version_id,max_passages=64):
    """Resumable current-source scan; cheap enough for task-end maintenance."""
    if type(max_passages) is not int or not 1<=max_passages<=256:raise ValueError('max_passages must be 1..256')
    ensure_schema(db)
    if not db.conn.execute('SELECT 1 FROM source_heads WHERE source_version_id=?',(source_version_id,)).fetchone():return dict(status='historical_source',saved=0,examined=0)
    run=db.conn.execute('SELECT * FROM working_outcome_runs WHERE source_version_id=?',(source_version_id,)).fetchone()
    if run and run['extractor']==VERSION and run['status']=='complete':return dict(status='complete',saved=0,examined=0,unchanged=True)
    start=run['next_ordinal'] if run and run['extractor']==VERSION else 0
    rows=db.conn.execute("SELECT id,text,ordinal FROM passages WHERE source_version_id=? AND ordinal>=? AND role IN ('user','assistant','unknown') ORDER BY ordinal LIMIT ?",(source_version_id,start,max_passages+1)).fetchall()
    saved=0
    for p in rows[:max_passages]:
        for sentence in re.split(r'(?<=[.!?])\s+|\n+',p['text']):
            sentence=sentence.strip()
            if 8<=len(sentence)<=1200:saved+=int(capture_work_outcome(db,p['id'],sentence)['saved'])
    status='bounded' if len(rows)>max_passages else 'complete'
    next_ordinal=rows[min(max_passages,len(rows))-1]['ordinal']+1 if rows else start
    with db.transaction() as conn:conn.execute('INSERT OR REPLACE INTO working_outcome_runs (source_version_id,next_ordinal,status,updated_at,extractor) VALUES (?,?,?,?,?)',(source_version_id,next_ordinal,status,utc_now(),VERSION))
    return dict(status=status,saved=saved,examined=min(max_passages,len(rows)),next_ordinal=next_ordinal)

def maintain_work_outcomes(db,project_id=None,limit=20):
    if type(limit) is not int or not 1<=limit<=100:raise ValueError('limit must be 1..100')
    ensure_schema(db)
    query='''SELECT h.source_version_id FROM source_heads h JOIN sources s ON s.id=h.source_id
        LEFT JOIN chats c ON c.id=s.chat_id LEFT JOIN working_outcome_runs r ON r.source_version_id=h.source_version_id
        WHERE (r.status IS NULL OR r.status!='complete' OR r.extractor!=?)''';params=[VERSION]
    if project_id is not None:query+=' AND c.project_id=?';params.append(project_id)
    rows=db.conn.execute(query+' ORDER BY h.observed_at DESC LIMIT ?',params+[limit]).fetchall()
    results=[capture_source_outcomes(db,r[0]) for r in rows]
    return dict(status='batch_complete',sources_processed=len(results),saved=sum(r['saved'] for r in results),runs=results)

def list_work_outcomes(db,project_id=None,include_history=False,limit=100):
    """Read-only, source-linked reports. No verification or newest-wins promotion."""
    if type(limit) is not int or not 1<=limit<=1000:raise ValueError('limit must be 1..1000')
    if not db.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='working_outcomes'").fetchone():return []
    query='SELECT * FROM working_outcomes WHERE 1=1';params=[]
    if project_id is not None:query+=' AND project_id=?';params.append(project_id)
    result=[]
    for row in db.conn.execute(query+' ORDER BY created_at DESC,id LIMIT ?',params+[limit]):
        entry=dict(row)
        legacy=entry.get('extractor','work-outcomes-v1')!=VERSION
        if legacy and not include_history:continue
        entry['legacy_unscoped']=legacy
        evidence=[dict(r) for r in db.conn.execute('''SELECT e.*,CASE WHEN h.source_version_id=e.source_version_id THEN 1 ELSE 0 END AS current
            FROM working_outcome_evidence e LEFT JOIN source_heads h ON h.source_id=e.source_id WHERE outcome_id=?''',(entry['id'],))]
        if not include_history:evidence=[r for r in evidence if r['current']]
        if not evidence:continue
        entry['task_scope']='source';entry['source_scope_ids']=sorted({e['source_id'] for e in evidence})
        entry['evidence']=evidence;entry['current']=any(r['current'] for r in evidence);entry['independent_fact_check']=False
        result.append(entry)
    return result

def capture_app_turn(db,conversation_id,scope,question,answer='',*,turn_id=None,created_at=None):
    """Remember the user's request, not a generated answer as a new fact.

    The complete assistant answer remains in conversations.py's existing archive.
    Genuine executed-work reports use capture_work_outcome on original evidence.
    """
    from .importer import import_chat
    if not isinstance(conversation_id,str) or not conversation_id.strip():raise ValueError('conversation_id required')
    if not isinstance(scope,dict):raise ValueError('scope required')
    if not isinstance(question,str) or not question.strip():raise ValueError('User request required')
    turn_id=str(turn_id or stable_id('app-request',conversation_id,question))
    source_uri='kvasir-conversation:'+conversation_id+':'+turn_id
    imported=import_chat(db,ChatInput('app-user:'+conversation_id+':'+turn_id,question[:100],
        [dict(id=turn_id,role='user',text=question,created_at=created_at or utc_now())],
        provider='kvasir-app-user',project_id=scope.get('project_id'),source_uri=source_uri,
        metadata=dict(format=VERSION,generated_answer_not_independent=True,assistant_answer_archived_separately=True)))
    return dict(imported,assistant_in_memory=False,assistant_policy='Generated answer remains conversation context, not independent evidence')