"""Incremental evidence proposals and explicit task-end knowledge maintenance."""
from datetime import datetime, timedelta, timezone
import re

from .knowledge import get_knowledge, save_knowledge, _project
from .models import stable_id, utc_now


def _selection(db, project_id, alias='c'):
    if project_id is None:
        return '', []
    return f' AND {alias}.project_id=?', [_project(db, project_id)]


def maintain_knowledge(db, project_id=None, *, limit=100):
    """Checkpoint new current passages and queue excerpts for deliberate review.

    This is a candidate generator, not an authority or factuality classifier.
    It never creates a knowledge record or promotes verification status.
    """
    if type(limit) is not int or not 1 <= limit <= 10000:
        raise ValueError('limit must be between 1 and 10000')
    restriction, params = _selection(db, project_id)
    candidates=[]
    with db.transaction() as conn:
        rows=conn.execute('''SELECT p.id,p.text,p.role FROM passages p
            JOIN source_versions v ON v.id=p.source_version_id
            JOIN source_heads h ON h.source_version_id=v.id
            JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
            WHERE NOT EXISTS (SELECT 1 FROM knowledge_scan k WHERE k.passage_id=p.id)'''
            + restriction + ' ORDER BY v.retrieved_at,p.ordinal,p.id LIMIT ?', params+[limit]).fetchall()
        for row in rows:
            conn.execute('INSERT INTO knowledge_scan VALUES (?,?)',(row['id'],utc_now()))
            if row['role'] not in {'user','assistant'}:
                continue
            # Preserve an exact contiguous excerpt. Proposed type is a retrieval
            # hint only, and source role is retained without assigning authority.
            excerpt=re.split(r'(?<=[.!?])\s+',row['text'],maxsplit=1)[0][:600].strip()
            if len(excerpt)<30:
                continue
            lower=excerpt.casefold()
            kind=('unresolved_question' if '?' in excerpt else 'preference'
                  if any(w in lower for w in ('prefer','i want','i like')) else 'procedure'
                  if any(w in lower for w in ('step','run ','first,')) else 'fact')
            identity=stable_id('knowledge_candidate',row['id'])
            conn.execute('''INSERT OR IGNORE INTO knowledge_candidates
                (id,passage_id,text,proposed_kind,source_role,created_at) VALUES (?,?,?,?,?,?)''',
                (identity,row['id'],excerpt,kind,row['role'],utc_now()))
            candidates.append({'id':identity,'passage_id':row['id'],'text':excerpt,
                'proposed_kind':kind,'source_role':row['role'],'status':'pending',
                'verification':'unverified','requires_deliberate_save':True})
    return {'status':'queued' if candidates else 'no_new_candidates','scanned_count':len(rows),
            'candidates':candidates,'knowledge_records_created':0,
            'checkpoint':'immutable passage IDs; new versions have new checkpoints'}


def complete_knowledge_task(db, observations, *, authorized=False):
    """Atomically save deliberately selected outcomes using existing authorization."""
    if authorized is not True:
        raise PermissionError('Saving knowledge requires authorization in the existing task')
    if not isinstance(observations,list) or any(not isinstance(item,dict) for item in observations):
        raise ValueError('observations must be a list of save_knowledge argument dictionaries')
    saved=[]
    with db.transaction() as conn:
        for observation in observations:
            record=save_knowledge(db,**observation)
            saved.append(record)
            conn.execute("UPDATE knowledge_candidates SET status='reviewed' WHERE passage_id=?",
                         (observation['passage_id'],))
    return {'status':'saved' if saved else 'no_changes','saved':saved,
            'verification_policy':'Caller attested only; no automatic authority or fact checking'}


def review_knowledge(db, project_id=None, *, max_age_days=90):
    """Read review needs without asserting that unlinked disagreements are resolved."""
    if type(max_age_days) is not int or max_age_days<1:
        raise ValueError('max_age_days must be a positive integer')
    restriction,params=_selection(db,project_id,'k')
    rows=db.conn.execute('SELECT k.id FROM knowledge_records k WHERE 1=1'+restriction,params).fetchall()
    cutoff=datetime.now(timezone.utc)-timedelta(days=max_age_days)
    review=[]
    current=[]
    for row in rows:
        record=get_knowledge(db,row['id'])
        reasons=[flag for flag in ('expired','review_due','historical') if record[flag]]
        if record['kind']=='unresolved_question':
            answered=db.conn.execute("SELECT 1 FROM knowledge_links WHERE relation='answers' AND to_id=?",(record['id'],)).fetchone()
            if not answered:
                reasons.append('unresolved_question')
        if record['contradictions']:
            reasons.append('explicit_contradiction')
        checked=record['verified_at']
        if not checked:
            reasons.append('verification_date_missing')
        elif datetime.fromisoformat(checked.replace('Z','+00:00'))<cutoff:
            reasons.append('verification_date_old')
        if not record['review_after']:
            reasons.append('review_deadline_missing')
        if reasons:
            review.append({'record_id':record['id'],'title':record['title'],'reasons':reasons,
                           'evidence_links':record['evidence_links']})
        if not record['historical']:
            current.append(record)
    groups={}
    for record in current:
        if record['subject'] and record['predicate']:
            groups.setdefault((record['project_id'],record['subject'].casefold(),record['predicate'].casefold()),[]).append(record)
    possible=[]
    for records in groups.values():
        if len({r['text'].casefold() for r in records})>1:
            possible.append({'record_ids':[r['id'] for r in records],
                'subject':records[0]['subject'],'predicate':records[0]['predicate'],
                'status':'potential_conflict_requires_review'})
    pending_restriction,pending_params=_selection(db,project_id)
    pending=db.conn.execute('''SELECT q.id,q.passage_id,q.proposed_kind,q.source_role,
            CASE WHEN h.source_version_id=p.source_version_id THEN 1 ELSE 0 END AS current
        FROM knowledge_candidates q JOIN passages p ON p.id=q.passage_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        LEFT JOIN source_heads h ON h.source_id=s.id LEFT JOIN chats c ON c.id=s.chat_id
        WHERE q.status='pending' '''+pending_restriction+' ORDER BY q.created_at,q.id',pending_params).fetchall()
    return {'status':'review_required' if review or possible or pending else 'clear',
        'record_count':len(rows),'review_items':review,'potential_conflicts':possible,
        'pending_candidates':[dict(row) for row in pending],
        'policy':'Missing evidence or competing statements require review; no automatic truth resolution.'}
