"""Bounded, source-backed association traversal used by task recall.

Activation is retrieval priority over recorded concept links, not a truth score
or a claim to biological learning. This module never writes to the store.
"""
from collections import defaultdict
import json
import re
from .search import BASE_SELECT, _result, _tokens
from .working_memory_resolution import resolve_working_memory


def _has(db,name):
    return db.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None


def _scope(db,value):
    if value is None:return None
    rows=db.conn.execute('SELECT id FROM projects WHERE id=? OR name=?',(value,value)).fetchall()
    ids={r[0] for r in rows}
    if len(ids)!=1:raise ValueError('Association recall needs one existing project')
    return ids.pop()


def _blocked_passages(db,projects):
    placeholders=','.join('?' for _ in projects)
    rows=[]
    if _has(db,'working_memory_records'):
        rows=[dict(r) for r in db.conn.execute('''SELECT w.*,s.kind AS source_kind,1 AS current
            FROM working_memory_records w JOIN source_heads h ON h.source_version_id=w.source_version_id
            JOIN sources s ON s.id=w.source_id WHERE w.project_id IN ('''+placeholders+''')
            ORDER BY COALESCE(w.source_created_at,w.created_at) DESC,w.id LIMIT 10001''',list(projects))]
    if len(rows)>10000:return set(),True
    resolution=resolve_working_memory(rows)
    blocked={r['passage_id'] for r in resolution['records'] if r['resolution']['status'] in
             {'superseded','expired','historical_source','unresolved_conflict','unresolved_correction','unresolved_evidence'}}
    if _has(db,'knowledge_records'):
        blocked.update(r[0] for r in db.conn.execute('''SELECT e.passage_id FROM knowledge_evidence e
            JOIN knowledge_records k ON k.id=e.record_id WHERE k.project_id IN ('''+placeholders+''')
            AND ((k.valid_until IS NOT NULL AND julianday(k.valid_until)<=julianday('now'))
              OR EXISTS(SELECT 1 FROM knowledge_records n WHERE n.supersedes_id=k.id))''',list(projects)))
    return blocked,False


def _assignment_rows(db,where,params,maximum):
    # Pair-level latest rejection overrides an older accepted/automatic assignment.
    return db.conn.execute('''SELECT a.*,c.name AS concept_name,c.aliases_json,
        (SELECT r.status FROM concept_reviews r JOIN concept_assignments sibling ON sibling.id=r.assignment_id
         WHERE sibling.concept_id=a.concept_id AND sibling.passage_id=a.passage_id
         ORDER BY r.sequence DESC LIMIT 1) AS review_status
        FROM concept_assignments a JOIN concepts c ON c.id=a.concept_id
        JOIN passages ap ON ap.id=a.passage_id JOIN source_heads ah ON ah.source_version_id=ap.source_version_id WHERE '''+where+'''
        ORDER BY a.concept_id,a.passage_id,a.id LIMIT ?''',list(params)+[maximum]).fetchall()


def _eligible_assignment(row):
    return row['review_status']!='rejected' and (row['review_status']=='accepted' or row['origin']=='automatic_literal_v1')


def recall_associations(db,query,project_id=None,seed_passage_ids=(),limit=3,max_concepts=8,max_degree=24):
    """Follow seed -> recorded concept -> associated original, within project.

    Seed IDs and query concept matches are checked against current stored rows.
    Rejected tags, generic high-degree hubs, stale sources and resolved historical
    choices do not propagate. No caller text, role or verification is trusted.
    """
    words=set(_tokens(query))
    if type(limit) is not int or not 0<=limit<=8:raise ValueError('limit must be 0..8')
    if type(max_concepts) is not int or not 1<=max_concepts<=16:raise ValueError('max_concepts must be 1..16')
    if type(max_degree) is not int or not 2<=max_degree<=64:raise ValueError('max_degree must be 2..64')
    if not isinstance(seed_passage_ids,(list,tuple)) or len(seed_passage_ids)>16 or any(not isinstance(x,str) for x in seed_passage_ids):
        raise ValueError('Provide at most sixteen source passage IDs')
    project=_scope(db,project_id)
    packet=dict(version=1,status='no_association',evidence=[],activation_trace=[],nodes=[],edges=[],
        coverage=dict(seed_passages_checked=0,concepts_considered=0,assignments_checked=0,high_degree_concepts_skipped=0,blocked_passages=0,scope_truncated=False),
        policy='Recorded associations are retrieval aids, not independent corroboration or truth probabilities. Read original sources; preserve speaker authority and correction state.')
    if not words or not limit or not _has(db,'concept_assignments'):return packet
    cache={}
    def original(identity):
        if identity not in cache:
            row=db.conn.execute(BASE_SELECT+' WHERE p.id=? AND h.source_version_id=v.id AND p.role NOT IN (\'system\',\'tool\')',(identity,)).fetchone()
            cache[identity]=_result(db,row) if row is not None else None
        value=cache[identity]
        if value is None or project is not None and value['project_id']!=project:return None
        if value.get('has_expired_decisions') or value.get('has_superseded_decisions'):return None
        return value
    seeds={}
    for identity in dict.fromkeys(seed_passage_ids):
        value=original(identity)
        if value:seeds[identity]=value
    projects={project} if project else {v['project_id'] for v in seeds.values() if v['project_id']}
    packet['coverage']['seed_passages_checked']=len(seed_passage_ids)
    if not projects:return packet
    blocked,truncated=_blocked_passages(db,projects)
    packet['coverage'].update(blocked_passages=len(blocked),scope_truncated=truncated)
    if truncated:return packet
    seeds={k:v for k,v in seeds.items() if k not in blocked and v['project_id'] in projects}
    routes={}
    # Direct query concepts resolve aliases conservatively through existing catalog.
    from .concepts import search_concepts
    matches=search_concepts(db,query)
    for concept in matches['concepts'][:max_concepts]:
        routes[concept['id']]=dict(seed=None,name=concept['name'],query_match=True,assignment=None)
    for identity,source in seeds.items():
        # Do not propagate from an opaque unrelated seed supplied by a caller.
        if not words & set(_tokens(source['text']+' '+str(source.get('title') or ''))):continue
        for raw in _assignment_rows(db,'a.passage_id=?',(identity,),64):
            if not _eligible_assignment(raw) or raw['quote'] not in source['text']:continue
            concrete=bool(words & set(_tokens(raw['concept_name'])))
            if not concrete and raw['review_status']!='accepted':continue
            routes.setdefault(raw['concept_id'],dict(seed=identity,name=raw['concept_name'],query_match=concrete,assignment=dict(raw)))
            if len(routes)>=max_concepts:break
        if len(routes)>=max_concepts:break
    ranked=[]
    for concept_id,route in list(routes.items())[:max_concepts]:
        packet['coverage']['concepts_considered']+=1
        rows=_assignment_rows(db,'a.concept_id=?',(concept_id,),256)
        valid=[];seen=set()
        for assignment in rows:
            if not _eligible_assignment(assignment):continue
            source=original(assignment['passage_id'])
            if not source or source['project_id'] not in projects or source['passage_id'] in blocked:continue
            if route['seed'] and source['project_id']!=seeds[route['seed']]['project_id']:continue
            if assignment['quote'] not in source['text']:continue
            if source['passage_id'] in seen:continue
            seen.add(source['passage_id']);valid.append((dict(assignment),source))
            if len(valid)>max_degree:break
        packet['coverage']['assignments_checked']+=len(rows)
        if len(valid)>max_degree or len(rows)==256:
            packet['coverage']['high_degree_concepts_skipped']+=1;continue
        for assignment,source in valid:
            if source['passage_id'] in seeds:continue
            # A match in the same stored conversation is context expansion, not a
            # new independent memory. Cross-chat associations are most useful.
            if route['seed'] and source['source_uri']==seeds[route['seed']]['source_uri']:continue
            reviewed=assignment['review_status']=='accepted'
            score=(3 if reviewed else 1)+(1 if route['query_match'] else 0)+1/max(1,len(valid))
            ranked.append((score,source['passage_id'],concept_id,route,assignment,source))
    nodes={};edges={};seen=set()
    for score,identity,concept_id,route,assignment,source in sorted(ranked,key=lambda r:(-r[0],r[1],r[2])):
        if identity in seen:continue
        seen.add(identity)
        evidence={k:source[k] for k in ('passage_id','source_id','source_version_id','source_uri','source_kind','chat_id','title','project_id','project_name','role','created_at','source_updated_at','current','partial_source','text','has_expired_decisions','has_superseded_decisions')}
        evidence.update(authority=({'user':'user_statement','assistant':'assistant_statement'}.get(source['role'],'external_claim') if source['source_kind']=='chat' else 'external_claim'),verification='unverified',association_concept_id=concept_id,association_concept=route['name'],read_source_id=identity,association_priority=round(score,4))
        seed=route['seed'];start='passage:'+seed if seed else 'query'
        concept_node='concept:'+concept_id;target='passage:'+identity
        path=[]
        if seed:
            seed_assignment=route['assignment']
            path.append(dict(source=start,target=concept_node,kind='recorded_concept_assignment',assignment_id=seed_assignment['id'],quote=seed_assignment['quote']))
            nodes[start]=dict(id=start,kind='passage',passage_id=seed,source_uri=seeds[seed]['source_uri'])
        else:path.append(dict(source=start,target=concept_node,kind='query_concept_match',matched_text=route['name']))
        path.append(dict(source=concept_node,target=target,kind='recorded_concept_assignment',assignment_id=assignment['id'],quote=assignment['quote']))
        nodes[concept_node]=dict(id=concept_node,kind='concept',concept_id=concept_id,title=route['name'])
        nodes[target]=dict(id=target,kind='passage',passage_id=identity,source_uri=source['source_uri'])
        for edge in path:edges[(edge['source'],edge['target'])]=edge
        trace=dict(seed_passage_id=seed,concept_id=concept_id,concept_name=route['name'],associated_passage_id=identity,path=path,reason='Followed a recorded concept association',priority=round(score,4))
        evidence['association_path']=path
        packet['evidence'].append(evidence);packet['activation_trace'].append(trace)
        if len(packet['evidence'])>=limit:break
    packet['nodes']=list(nodes.values());packet['edges']=list(edges.values())
    packet['status']='associated_sources_found' if packet['evidence'] else 'no_association'
    return packet