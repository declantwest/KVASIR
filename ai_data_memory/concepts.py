"""Automatic and reviewed passage concepts with bounded project bridges.

Assignments and reviews never change the authority of their supporting sources.
Enabled local vectors may add explicitly suggested same-policy project bridges.
There is no recursive graph traversal.
"""
import json
import re
import unicodedata
from .models import stable_id, utc_now
from .search import BASE_SELECT, _result, _tokens


def _text(value, name, maximum=1200):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f'{name} must be nonempty text of at most {maximum} characters')
    return value.strip()


def _normal(value):
    return ' '.join(re.findall(r'[^\W_]+', ''.join(c for c in unicodedata.normalize('NFKD', value.casefold()) if not unicodedata.combining(c))))


def _project(db, value):
    _text(value, 'project', 300)
    rows = db.conn.execute('SELECT id FROM projects WHERE id=? OR name=? COLLATE NOCASE', (value,value)).fetchall()
    if len(rows) != 1:
        raise ValueError('Project must resolve uniquely')
    return rows[0][0]


def save_concept(db, name, topic, sense, definition, aliases=None, *, automatic=False):
    if type(automatic) is not bool:
        raise ValueError('automatic must be boolean')
    values = [_text(v,n) for v,n in ((name,'name'),(topic,'topic'),(sense,'sense'),(definition,'definition'))]
    if aliases is None:
        aliases = []
    if not isinstance(aliases,list) or len(aliases)>32:
        raise ValueError('aliases must be a list of at most 32 strings')
    aliases = sorted(set(_text(a,'alias',100) for a in aliases))
    if not _normal(name) or any(not _normal(a) for a in aliases):
        raise ValueError('Concept names and aliases require word characters')
    payload = json.dumps([*values,aliases],ensure_ascii=False)
    with db.transaction() as conn:
        old=conn.execute('SELECT * FROM concepts WHERE name=? COLLATE NOCASE AND topic=? COLLATE NOCASE AND sense=? COLLATE NOCASE',values[:3]).fetchone()
        key=old['id'] if old else stable_id('concept',*[_normal(v) for v in values[:3]])
        if old and not conn.execute('SELECT 1 FROM concept_versions WHERE concept_id=?',(key,)).fetchone():
            previous=json.dumps([old['name'],old['topic'],old['sense'],old['definition'],json.loads(old['aliases_json'])],ensure_ascii=False)
            conn.execute('INSERT INTO concept_versions(concept_id,payload_json,recorded_at) VALUES(?,?,?)',(key,previous,old['created_at']))
        conn.execute('INSERT INTO concepts VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET definition=excluded.definition,aliases_json=excluded.aliases_json',
                     (key,*values,json.dumps(aliases),utc_now()))
        latest=conn.execute('SELECT payload_json FROM concept_versions WHERE concept_id=? ORDER BY sequence DESC LIMIT 1',(key,)).fetchone()
        if not latest or latest[0]!=payload:
            conn.execute('INSERT INTO concept_versions(concept_id,payload_json,recorded_at) VALUES(?,?,?)',(key,payload,utc_now()))
            if not automatic:
                conn.execute('UPDATE concept_index_epoch SET epoch=epoch+1 WHERE singleton=1')
        conn.execute('DELETE FROM concept_terms WHERE concept_id=?',(key,))
        conn.executemany('INSERT OR IGNORE INTO concept_terms VALUES(?,?)',[(_normal(term),key) for term in [name,*aliases]])
    return {'id':key,'status':'saved'}


def search_concepts(db, query):
    _tokens(query)  # shared length/type checks
    phrase = ' '+_normal(query)+' '
    found=[]
    words=_normal(query).split()
    terms=sorted({' '.join(words[i:i+n]) for n in range(1,min(12,len(words))+1) for i in range(len(words)-n+1)})
    ids=set()
    for offset in range(0,len(terms),800):
        chunk=terms[offset:offset+800]
        ids.update(r[0] for r in db.conn.execute('SELECT DISTINCT concept_id FROM concept_terms WHERE term IN ('+','.join('?' for _ in chunk)+')',chunk))
    for key in sorted(ids):
        row=db.conn.execute('SELECT c.*,EXISTS(SELECT 1 FROM automatic_concepts a WHERE a.concept_id=c.id) automatic FROM concepts c WHERE c.id=?',(key,)).fetchone()
        terms = [row['name'],*json.loads(row['aliases_json'])]
        matches=[term for term in terms if ' '+_normal(term)+' ' in phrase]
        if matches:
            found.append({**dict(row),'matched_terms':matches})
    # A curated sense takes priority over a previously generated literal label.
    curated_terms={_normal(t) for item in found if not item['automatic'] for t in item['matched_terms']}
    for item in found:
        if item['automatic']:
            item['matched_terms']=[t for t in item['matched_terms'] if _normal(t) not in curated_terms]
    found=[item for item in found if item['matched_terms']]
    # An alias shared by distinct senses cannot resolve the query by itself.
    counts={}
    for item in found:
        for term in set(_normal(t) for t in item['matched_terms']):
            counts[term]=counts.get(term,0)+1
    resolved=[item for item in found if any(counts[_normal(t)]==1 for t in item['matched_terms'])]
    return {'concepts':resolved,'ambiguous': [i['id'] for i in found if i not in resolved]}


def link_concepts(db, from_id, to_id, explanation):
    explanation=_text(explanation,'explanation')
    key=stable_id('concept_edge',from_id,to_id,explanation)
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO concept_edges VALUES(?,?,?,?,?)',(key,from_id,to_id,explanation,utc_now()))
    return {'id':key,'status':'saved','scope':'Curated retrieval aid, not independent evidence'}


def assign_concept(db, concept_id, passage_id, quote, relation='mentions', origin='term_candidate'):
    quote=_text(quote,'quote')
    origin=_text(origin,'origin',100)
    if relation not in ('mentions','explains','applies','analogy'):
        raise ValueError('Unknown assignment relation')
    row=db.conn.execute('''SELECT p.text,p.role,s.kind FROM passages p JOIN source_versions v ON v.id=p.source_version_id
        JOIN sources s ON s.id=v.source_id WHERE p.id=?''',(passage_id,)).fetchone()
    if not row or row['role'] in ('system','tool') or (row['role'] not in ('user','assistant') and row['kind'] not in ('file','web')) or quote not in row['text']:
        raise ValueError('Exact quote from a user/assistant or imported file/web passage required')
    key=stable_id('concept_assignment',concept_id,passage_id,quote,relation,origin)
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO concept_assignments VALUES(?,?,?,?,?,?,?)',
                     (key,concept_id,passage_id,quote,relation,origin,utc_now()))
    automatic=origin=='automatic_literal_v1'
    return {'id':key,'status':'automatic_indexed' if automatic else 'candidate',
            'policy':'Automatic literal indexing is searchable immediately; source authority is unchanged.' if automatic else
                     'Manually proposed assignments participate after acceptance; automatic ingestion has no review gate.'}


def review_concept_assignment(db, assignment_id, status, rationale):
    if status not in ('accepted','rejected'):
        raise ValueError('status must be accepted or rejected')
    rationale=_text(rationale,'rationale')
    with db.transaction() as conn:
        conn.execute('INSERT INTO concept_reviews(assignment_id,status,rationale,reviewed_at) VALUES(?,?,?,?)',
                     (assignment_id,status,rationale,utc_now()))
    return {'id':assignment_id,'status':status,'scope':'Assignment review only; source authority unchanged'}


def list_concept_assignments(db, limit=50):
    if type(limit) is not int or not 1<=limit<=200:
        raise ValueError('limit must be 1..200')
    rows=db.conn.execute('''SELECT a.*,COALESCE((SELECT status FROM concept_reviews r
        WHERE r.assignment_id=a.id ORDER BY sequence DESC LIMIT 1),
        CASE WHEN a.origin='automatic_literal_v1' THEN 'automatic_indexed' ELSE 'candidate' END) status
        FROM concept_assignments a ORDER BY a.created_at DESC,a.id LIMIT ?''',(limit,)).fetchall()
    return {'assignments':[dict(r) for r in rows]}


def configure_concept_policy(db, project_id, eligible_projects, automatic=False, automatic_projects=False):
    project_id=_project(db,project_id)
    if type(automatic) is not bool or type(automatic_projects) is not bool or not isinstance(eligible_projects,list) or len(eligible_projects)>32:
        raise ValueError('Explicit project list and boolean automatic required')
    eligible=sorted(set(_project(db,p) for p in eligible_projects)-{project_id})
    with db.transaction() as conn:
        conn.execute('INSERT OR REPLACE INTO concept_policy VALUES(?,?,?,?)',(project_id,json.dumps(eligible),int(automatic),utc_now()))
        conn.execute('INSERT OR REPLACE INTO concept_discovery_policy VALUES(?,?)',(project_id,int(automatic_projects)))
    return {'project_id':project_id,'eligible_projects':eligible,'automatic':automatic,'automatic_projects':automatic_projects}


def queue_concept_candidates(db, project_id=None, limit=100, *, source_version_id=None):
    if type(limit) is not int or not 1<=limit<=1000:
        raise ValueError('limit must be 1..1000')
    args=[]
    where=" WHERE h.source_version_id=v.id AND p.role IN ('user','assistant')"
    if project_id is not None:
        where+=' AND c.project_id=?'
        args.append(_project(db,project_id))
    if source_version_id is not None:
        where+=' AND v.id=?'
        args.append(source_version_id)
    # Scan current sources; never infer an accepted application from a word.
    rows=db.conn.execute(BASE_SELECT+where+' ORDER BY p.id',args).fetchall()
    added=[]
    for row in rows:
        for concept in search_concepts(db,row['text'])['concepts']:
            exists=db.conn.execute('SELECT 1 FROM concept_assignments WHERE passage_id=? AND concept_id=?',(row['id'],concept['id'])).fetchone()
            if exists:
                continue
            added.append(assign_concept(db,concept['id'],row['id'],row['text'][:1200]))
            if len(added)>=limit:
                return {'queued':added,'bounded':True}
    return {'queued':added,'bounded':False}


def search_related(db, query, project_id, eligible_projects=None, max_context_chars=6000, mode=None):
    project=_project(db,project_id)
    if type(max_context_chars) is not int or not 500<=max_context_chars<=12000:
        raise ValueError('related context budget must be 500..12000')
    policy=db.conn.execute('SELECT * FROM concept_policy WHERE project_id=?',(project,)).fetchone()
    if eligible_projects is None:
        discovery=db.conn.execute('SELECT automatic_projects FROM concept_discovery_policy WHERE project_id=?',(project,)).fetchone()
        if not policy or (discovery and discovery[0]):
            eligible=[r[0] for r in db.conn.execute('SELECT id FROM projects')]
        else:
            eligible=json.loads(policy['eligible_json'])
    else:
        if not isinstance(eligible_projects,list) or len(eligible_projects)>32:
            raise ValueError('eligible_projects must be a list of at most 32 projects')
        eligible=[_project(db,p) for p in eligible_projects]
    eligible=set(eligible)-{project}
    matches=search_concepts(db,query)
    packet={'status':'no_match','project_id':project,'related_context':[],
            'ambiguous_concepts':matches['ambiguous'],'context_chars':0,'omitted_count':0,
            'policy':'Related examples only. Read sources; preserve project decisions and source authority. Not independently fact checked.'}
    paths={}
    for concept in matches['concepts']:
        paths.setdefault(concept['id'],(concept['name'],[]))
        for edge in db.conn.execute('SELECT * FROM concept_edges WHERE from_id=?',(concept['id'],)):
            paths.setdefault(edge['to_id'],(concept['name'],[edge['explanation']]))
    ranked=[]
    words=set(_tokens(query))
    for concept_id,(name,path) in paths.items():
        rows=db.conn.execute('SELECT a.* FROM concept_assignments a WHERE concept_id=?',(concept_id,)).fetchall()
        for assignment in rows:
            review=db.conn.execute('''SELECT r.status FROM concept_reviews r JOIN concept_assignments a ON a.id=r.assignment_id
                WHERE a.concept_id=? AND a.passage_id=? ORDER BY r.sequence DESC LIMIT 1''',
                (concept_id,assignment['passage_id'])).fetchone()
            if review and review[0]=='rejected':
                continue
            reviewed=bool(review and review[0]=='accepted')
            if not reviewed and assignment['origin']!='automatic_literal_v1':
                continue
            row=db.conn.execute(BASE_SELECT+" WHERE p.id=? AND h.source_version_id=v.id",(assignment['passage_id'],)).fetchone()
            if not row or row['project_id'] not in eligible:
                continue
            # A historical analogy cannot become a field implementation claim.
            own_review=db.conn.execute('SELECT status FROM concept_reviews WHERE assignment_id=? ORDER BY sequence DESC LIMIT 1',(assignment['id'],)).fetchone()
            score=10-2*len(path)+len(words & set(_tokens(assignment['quote'])))+(50 if own_review and own_review[0]=='accepted' else 0)
            ranked.append((score,row['id'],assignment,row,name,path,reviewed))
    seen=set()
    for score,pid,assignment,row,name,path,reviewed in sorted(ranked,key=lambda x:(-x[0],x[1])):
        if pid in seen:
            continue
        seen.add(pid)
        full=_result(db,row)
        evidence={key:full[key] for key in ('passage_id','source_id','source_version_id','source_uri',
            'project_id','project_name','role','current','partial_source','created_at','source_updated_at')}
        evidence['text']=assignment['quote']
        evidence['verification']='not_independently_fact_checked'
        evidence['source_review_required']=True
        evidence['has_expired_decisions']=full['has_expired_decisions']
        evidence['full_passage_deferred']=True
        item={'source':evidence,'relation':assignment['relation'],'concept':name,
              'connection_path':path,'reason': ('Shared reviewed concept: ' if reviewed else 'Automatically indexed shared wording: ')+name+('. '+ ' '.join(path) if path else ''),
              'indexing': 'reviewed' if reviewed else 'automatic_literal',
              'assignment_id':assignment['id'],'score':score,'assessment_required':True}
        item['retrieval_channels'] = ['keyword']
        if len(packet['related_context'])>=2:
            packet['omitted_count']+=1
            continue
        packet['related_context'].append(item)
        packet['status']='found'
        if len(json.dumps(packet,ensure_ascii=False))>max_context_chars-32:
            packet['related_context'].pop()
            packet['omitted_count']+=1
    # Fill remaining related-example slots using only the same eligible projects.
    # These are suggestions independent of reviewed concept assignments, never
    # automatic verified factual links or changes to the project policy.
    from .hybrid_search import configured_mode
    if configured_mode(db, mode) != 'keyword' and len(packet['related_context']) < 2:
        from .search import search_memory
        candidates = []
        for related_project in sorted(eligible):
            matches = search_memory(db, query, project_id=related_project, limit=2, mode='vector')
            if matches.get('effective_mode') == 'keyword':
                packet['semantic_fallback'] = matches.get('fallback')
                break
            for match in matches['results']:
                if match['passage_id'] not in seen:
                    candidates.append(match)
        for match in sorted(candidates, key=lambda m: (-m['score'], m['passage_id'])):
            if match['passage_id'] in seen:
                continue
            seen.add(match['passage_id'])
            source = {key: match[key] for key in ('passage_id','source_id','source_version_id','source_uri',
                'project_id','project_name','role','current','partial_source','created_at','source_updated_at','text')}
            source.update(verification='not_independently_fact_checked', source_review_required=True,
                          full_passage_deferred=False)
            item = {'source': source, 'relation': 'suggested_semantic_similarity',
                    'connection_path': [], 'reason': 'Local semantic similarity; suggested relationship only.',
                    'indexing': 'local_vector', 'score': match['score'],
                    'retrieval_channels': ['vector'], 'assessment_required': True}
            if len(packet['related_context']) >= 2:
                packet['omitted_count'] += 1
                continue
            packet['related_context'].append(item)
            if len(json.dumps(packet,ensure_ascii=False)) > max_context_chars-32:
                packet['related_context'].pop()
                packet['omitted_count'] += 1
    packet['status']='found' if packet['related_context'] else 'budget_exhausted' if packet['omitted_count'] else 'no_match'
    for _ in range(5):
        packet['context_chars']=len(json.dumps(packet,ensure_ascii=False))
    return packet


def attach_related(db, packet, query, project_id, include_related, max_context_chars, mode=None):
    if include_related is not None and type(include_related) is not bool:
        raise ValueError('include_related must be a boolean or None')
    if project_id is None or include_related is False:
        return packet
    try:
        project=_project(db,project_id)
    except ValueError:
        if include_related is None:
            return packet
        raise
    policy=db.conn.execute('SELECT automatic FROM concept_policy WHERE project_id=?',(project,)).fetchone()
    default=db.conn.execute('SELECT related_default FROM automatic_index_settings WHERE singleton=1').fetchone()[0]
    if include_related is None and not (policy[0] if policy else default):
        return packet
    remaining=max_context_chars-len(json.dumps(packet,ensure_ascii=False))-100
    if remaining<500:
        marker={'status':'budget_exhausted','related_context':[],
                'next_action':'Call search_related for a separate bounded related-evidence packet.'}
        if len(json.dumps(packet,ensure_ascii=False))+len(json.dumps(marker,ensure_ascii=False))+64<max_context_chars:
            packet['related_projects']=marker
            if 'context_chars' in packet:
                for _ in range(5):
                    packet['context_chars']=len(json.dumps(packet,ensure_ascii=False))
        return packet
    related=search_related(db,query,project,max_context_chars=min(6000,remaining),mode=mode)
    packet['related_projects']=related
    while related['related_context'] and len(json.dumps(packet,ensure_ascii=False))>max_context_chars-32:
        related['related_context'].pop()
        related['omitted_count']+=1
    if len(json.dumps(packet,ensure_ascii=False))>max_context_chars-32:
        del packet['related_projects']
    else:
        related['status']='found' if related['related_context'] else 'budget_exhausted' if related['omitted_count'] else 'no_match'
        for _ in range(5):
            related['context_chars']=len(json.dumps(related,ensure_ascii=False))
            packet['context_chars']=len(json.dumps(packet,ensure_ascii=False))
    return packet
