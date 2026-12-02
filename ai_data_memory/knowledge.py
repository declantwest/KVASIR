"""Small immutable knowledge records with exact, separately loaded evidence."""
import json
from datetime import datetime, timezone

from .models import stable_id, utc_now, validate_date
from .textops import normalize_text

KINDS = {'fact', 'decision', 'preference', 'procedure', 'unresolved_question'}
AUTHORITIES = {'user_decision', 'assistant_suggestion', 'external_claim'}


def _past(value, now):
    return bool(value and datetime.fromisoformat(value.replace('Z', '+00:00')) <= now)


def _project(db, project):
    if project is None:
        return None
    rows = db.conn.execute('SELECT id FROM projects WHERE id=? OR name=?', (project, project)).fetchall()
    ids = {row[0] for row in rows}
    if len(ids) != 1:
        raise ValueError('Project must identify exactly one existing project')
    return ids.pop()


def save_knowledge(db, text, kind, passage_id, *, authority='assistant_suggestion',
                   title=None, aliases=None, project_id=None, verification='unverified',
                   evidence=None, verified_at=None, review_after=None, valid_until=None,
                   supersedes_id=None, subject=None, predicate=None, evidence_quote=None):
    """Save a reviewed excerpt or a concise paraphrase backed by an exact quote.

    Verification is caller attested, never inferred by extraction. A paraphrase
    requires an explicit evidence_quote; semantic entailment still needs review.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 1200:
        raise ValueError('Knowledge text must contain 1–1200 characters')
    if not isinstance(kind, str) or not isinstance(authority, str) or kind not in KINDS or authority not in AUTHORITIES:
        raise ValueError('Unsupported knowledge kind or authority')
    if not isinstance(verification, str) or verification not in {'unverified', 'source_checked', 'fact_checked'}:
        raise ValueError('Unsupported verification')
    for name, value in (('passage_id', passage_id), ('supersedes_id', supersedes_id),
                        ('project_id', project_id), ('evidence', evidence)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f'{name} must be a nonblank string')
    if passage_id is None:
        raise ValueError('Evidence passage is required')
    if verification != 'unverified' and (not isinstance(evidence, str) or not evidence.strip() or not verified_at):
        raise ValueError('Checked records require evidence and verified_at')
    now = datetime.now(timezone.utc)
    for value in (verified_at, review_after, valid_until):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError('Dates must be nonblank ISO 8601 strings')
        validate_date(value)
    if verified_at and not _past(verified_at, now):
        raise ValueError('Verification date cannot be in the future')
    if verified_at:
        checked = datetime.fromisoformat(verified_at.replace('Z', '+00:00'))
        for deadline in (review_after, valid_until):
            if deadline and datetime.fromisoformat(deadline.replace('Z', '+00:00')) <= checked:
                raise ValueError('Review and expiry dates must follow verification')
    if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 300):
        raise ValueError('Invalid title')
    for value in (subject, predicate):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError('Subject and predicate must be nonblank strings')
    if aliases is None:
        aliases = []
    if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() or len(a)>200 for a in aliases):
        raise ValueError('Aliases must be a list of nonblank strings, at most 200 characters each')
    aliases = sorted(set(a.strip() for a in aliases))
    with db.transaction() as conn:
        passage = conn.execute('''SELECT p.*,s.kind AS source_kind,c.project_id
            FROM passages p JOIN source_versions v ON v.id=p.source_version_id
            JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
            WHERE p.id=?''', (passage_id,)).fetchone()
        if passage is None:
            raise ValueError('Evidence passage does not exist')
        if authority == 'user_decision' and passage['role'] != 'user':
            raise ValueError('User decisions require user evidence')
        if authority == 'assistant_suggestion' and passage['role'] != 'assistant':
            raise ValueError('Assistant suggestions require assistant evidence')
        if authority == 'external_claim' and passage['source_kind'] not in {'web','file'} and verification != 'fact_checked':
            raise ValueError('External claims require external source or independent checked evidence')
        if project_id is not None and _project(db, project_id) != passage['project_id']:
            raise ValueError('Record project must match evidence')
        project_id = passage['project_id']
        quote = text if evidence_quote is None else evidence_quote
        if not isinstance(quote, str) or not quote.strip() or normalize_text(quote) not in normalize_text(passage['text']):
            raise ValueError('Evidence quote must be an exact normalized excerpt of its passage')
        payload = dict(text=text.strip(),kind=kind,passage_id=passage_id,authority=authority,
                       title=title or text[:100],aliases=aliases,project_id=project_id,
                       verification=verification,evidence=evidence,verified_at=verified_at,
                       review_after=review_after,valid_until=valid_until,supersedes_id=supersedes_id,
                       subject=subject,predicate=predicate,quote=quote)
        record_id = stable_id('knowledge', json.dumps(payload,sort_keys=True,ensure_ascii=False))
        if supersedes_id:
            old = conn.execute('SELECT * FROM knowledge_records WHERE id=?',(supersedes_id,)).fetchone()
            if old is None or old['project_id'] != project_id or old['kind'] != kind:
                raise ValueError('Superseded record must exist with the same project and kind')
            if old['authority'] == 'user_decision' and authority != 'user_decision':
                raise ValueError('Replacing a user decision requires new user evidence')
            newer = conn.execute('SELECT id FROM knowledge_records WHERE supersedes_id=?',(supersedes_id,)).fetchone()
            if newer and newer['id'] != record_id:
                raise ValueError('Supersede the latest record in the chain')
        conn.execute('''INSERT OR IGNORE INTO knowledge_records
            (id,project_id,kind,title,text,authority,verification,evidence,verified_at,
             review_after,valid_until,created_at,supersedes_id,subject,predicate)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (record_id,project_id,kind,payload['title'],text.strip(),authority,verification,
             evidence,verified_at,review_after,valid_until,utc_now(),supersedes_id,subject,predicate))
        conn.execute('INSERT OR IGNORE INTO knowledge_evidence VALUES (?,?,?)',(record_id,passage_id,quote))
        conn.executemany('INSERT OR IGNORE INTO knowledge_aliases VALUES (?,?)',[(record_id,a) for a in aliases])
    return get_knowledge(db,record_id)


def get_knowledge(db, record_id, *, include_evidence=False):
    row = db.conn.execute('SELECT * FROM knowledge_records WHERE id=?',(record_id,)).fetchone()
    if row is None:
        raise ValueError('Knowledge record does not exist')
    result = dict(row)
    body_fields = ',e.quote,p.text AS passage_text' if include_evidence else ''
    sources = db.conn.execute('''SELECT e.passage_id,p.source_version_id,p.role,
        p.created_at AS source_created_at,v.source_id,v.retrieved_at,v.source_updated_at,
        s.uri AS source_uri,CASE WHEN h.source_version_id=v.id THEN 1 ELSE 0 END AS current,
        v.metadata_json''' + body_fields + '''
        FROM knowledge_evidence e JOIN passages p ON p.id=e.passage_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        LEFT JOIN source_heads h ON h.source_id=s.id WHERE e.record_id=?''',(record_id,)).fetchall()
    result['evidence_links'] = []
    for source in sources:
        item = dict(source)
        item['current'] = bool(item['current'])
        item['partial_source'] = bool(json.loads(item.pop('metadata_json')).get('partial',False))
        result['evidence_links'].append(item)
    successor = db.conn.execute('SELECT id FROM knowledge_records WHERE supersedes_id=?',(record_id,)).fetchone()
    result['superseded_by'] = successor[0] if successor else None
    result['active'] = successor is None
    result['current'] = bool(sources) and all(r['current'] for r in sources)
    result['historical'] = not result['active'] or not result['current']
    now = datetime.now(timezone.utc)
    result['expired'] = _past(row['valid_until'],now)
    result['review_due'] = _past(row['review_after'],now)
    result['aliases'] = [r[0] for r in db.conn.execute('SELECT alias FROM knowledge_aliases WHERE record_id=? ORDER BY alias',(record_id,))]
    result['relationships'] = [dict(r) for r in db.conn.execute('SELECT * FROM knowledge_links WHERE from_id=? OR to_id=?',(record_id,record_id))]
    result['contradictions'] = [r for r in result['relationships'] if r['relation']=='contradicts']
    result['reuse_policy'] = 'review_required' if result['historical'] or result['expired'] or result['review_due'] or result['contradictions'] else 'inspect_authority_and_verification'
    return result


def list_knowledge(db, *, project_id=None, include_history=False, limit=100):
    if not isinstance(limit,int) or isinstance(limit,bool) or not 1 <= limit <= 10000:
        raise ValueError('limit must be between 1 and 10000')
    params = []
    sql = 'SELECT id FROM knowledge_records'
    if project_id is not None:
        sql += ' WHERE project_id=?'
        params.append(_project(db,project_id))
    sql += ' ORDER BY created_at,id'
    results = []
    for row in db.conn.execute(sql,params):
        record = get_knowledge(db,row[0])
        if include_history or not record['historical']:
            results.append(record)
        if len(results) >= limit:
            break
    return results


def add_knowledge_link(db, from_id, relation, to_id, *, evidence_passage_id=None):
    if relation not in {'contradicts','related_to','depends_on','answers','alias_of'} or from_id==to_id:
        raise ValueError('Invalid knowledge relationship')
    with db.transaction() as conn:
        records = [get_knowledge(db,i) for i in (from_id,to_id)]
        if records[0]['project_id'] != records[1]['project_id']:
            raise ValueError('Knowledge relationships require the same project')
        if evidence_passage_id and not conn.execute('SELECT 1 FROM passages WHERE id=?',(evidence_passage_id,)).fetchone():
            raise ValueError('Relationship evidence does not exist')
        link_id = stable_id('knowledge_link',from_id,relation,to_id)
        conn.execute('INSERT OR IGNORE INTO knowledge_links VALUES (?,?,?,?,?,?)',
                     (link_id,from_id,relation,to_id,evidence_passage_id,utc_now()))
    return {'id':link_id,'from_id':from_id,'relation':relation,'to_id':to_id}
