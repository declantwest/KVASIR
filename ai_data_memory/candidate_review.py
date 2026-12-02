"""Bounded candidate inspection and explicitly attested review actions."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from .knowledge import get_knowledge, save_knowledge, add_knowledge_link, _project
from .knowledge_search import search_knowledge
from .models import utc_now, validate_date
from .textops import normalize_text

ACTIONS = {'accept', 'edit', 'reject', 'defer', 'link_evidence', 'supersede', 'answer'}


def _candidate(db, identity):
    row = db.conn.execute('''SELECT q.*,p.text AS source_excerpt,p.role,
        p.created_at AS source_date,p.source_version_id,c.project_id,pr.name AS project,
        v.source_updated_at,v.retrieved_at,s.uri AS source_uri,v.metadata_json,
        CASE WHEN h.source_version_id=v.id THEN 1 ELSE 0 END AS current
        FROM knowledge_candidates q JOIN passages p ON p.id=q.passage_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        LEFT JOIN source_heads h ON h.source_id=s.id LEFT JOIN chats c ON c.id=s.chat_id
        LEFT JOIN projects pr ON pr.id=c.project_id WHERE q.id=?''', (identity,)).fetchone()
    if not row:
        raise ValueError('Candidate does not exist')
    item = dict(row)
    item['current'] = bool(item['current'])
    item['partial_source'] = bool(json.loads(item.pop('metadata_json')).get('partial'))
    item['audit'] = [dict(r) for r in db.conn.execute(
        'SELECT * FROM candidate_review_events WHERE candidate_id=? ORDER BY created_at,id', (identity,))]
    item['defer_until'] = None
    if item['audit'] and item['audit'][-1]['action'] == 'defer':
        item['defer_until'] = json.loads(item['audit'][-1]['payload_json'])['defer_until']
    return item


def list_review_candidates(db, project_id=None, *, limit=20, include_deferred=False):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('limit must be between 1 and 100')
    if type(include_deferred) is not bool:
        raise ValueError('include_deferred must be boolean')
    project = _project(db, project_id) if project_id is not None else None
    restriction = ' AND c.project_id=?' if project is not None else ''
    rows = db.conn.execute('''SELECT q.id,q.created_at,
        (SELECT e.payload_json FROM candidate_review_events e WHERE e.candidate_id=q.id
         ORDER BY e.created_at DESC,e.id DESC LIMIT 1) AS latest_payload
        FROM knowledge_candidates q
        JOIN passages p ON p.id=q.passage_id JOIN source_versions v ON v.id=p.source_version_id
        JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
        WHERE q.status='pending' ''' + restriction + ' ORDER BY q.created_at,q.id',
        [project] if project else []).fetchall()
    now = datetime.now(timezone.utc)
    items, deferred_count = [], 0
    for row in rows:
        deferred = json.loads(row['latest_payload'] or '{}').get('defer_until')
        if deferred and datetime.fromisoformat(deferred.replace('Z', '+00:00')) > now:
            deferred_count += 1
            if not include_deferred:
                continue
        if len(items) >= limit:
            continue
        item = _candidate(db, row['id'])
        related = search_knowledge(db, item['text'], project_id=item['project_id'], limit=5,
                                   max_context_chars=20000)['results']
        related = [r for r in related if r['project_id'] == item['project_id']]
        item['related_records'] = related
        item['possible_duplicates'] = [r['id'] for r in related
            if normalize_text(r['text']) == normalize_text(item['text'])]
        item['possible_contradictions'] = [r['id'] for r in related
            if r['contradictions'] or r['subject'] and r['predicate']]
        item['comparison_policy'] = 'Lexical relatedness and structured conflicts are review leads, not semantic contradiction judgments.'
        item['suggested_review_after'] = (now + timedelta(days=30)).isoformat()
        item['suggestion_policy'] = 'Thirty-day scheduling hint only; no automatic verification or expiry.'
        items.append(item)
    oldest = rows[0]['created_at'] if rows else None
    return {'status': 'review_required' if rows else 'clear', 'pending_count': len(rows),
            'deferred_count': deferred_count, 'oldest_pending_at': oldest,
            'oldest_pending_age_days': max(0, (now - datetime.fromisoformat(oldest.replace('Z', '+00:00'))).total_seconds()/86400) if oldest else None,
            'limit': limit, 'items': items,
            'has_more': len(rows) - (0 if include_deferred else deferred_count) > len(items),
            'policy': 'Tentative user text is not approval. Assistant suggestions remain suggestions. Exact quotes establish source support, not independent truth.'}


def review_candidate(db, candidate_id, action, *, reviewer, reason=None, record=None,
                     target_record_id=None, evidence_passage_id=None, evidence_quote=None,
                     defer_until=None):
    if action not in ACTIONS:
        raise ValueError('Unsupported candidate review action')
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError('Named reviewer is required')
    if reason is not None and (not isinstance(reason, str) or not reason.strip()):
        raise ValueError('Reason must be nonblank text')
    if action in {'reject', 'defer'} and not reason:
        raise ValueError('Reject and defer require a reason')
    with db.transaction() as conn:
        item = _candidate(db, candidate_id)
        if item['status'] != 'pending':
            raise ValueError('Candidate is already resolved; review history remains immutable')
        payload = {}
        result = None
        if action == 'defer':
            validate_date(defer_until)
            if not defer_until or datetime.fromisoformat(defer_until.replace('Z', '+00:00')) <= datetime.now(timezone.utc):
                raise ValueError('Deferral requires a future timezone-aware date')
            payload['defer_until'] = defer_until
        elif action == 'link_evidence':
            if not target_record_id:
                raise ValueError('Link evidence requires a target record')
            target = get_knowledge(db, target_record_id)
            passage_id = evidence_passage_id or item['passage_id']
            row = conn.execute('''SELECT p.text,p.role,c.project_id FROM passages p
                JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
                LEFT JOIN chats c ON c.id=s.chat_id WHERE p.id=?''', (passage_id,)).fetchone()
            if not row or row['project_id'] != target['project_id'] or target['project_id'] != item['project_id']:
                raise ValueError('Evidence and candidate must belong to the target project')
            quote = evidence_quote or item['text']
            if not isinstance(quote, str) or not quote.strip() or normalize_text(quote) not in normalize_text(row['text']):
                raise ValueError('Link requires an exact evidence excerpt')
            if (target['authority'] == 'user_decision' and row['role'] != 'user'
                    or target['authority'] == 'assistant_suggestion' and row['role'] != 'assistant'):
                raise ValueError('Supporting evidence must preserve speaker authority')
            conn.execute('INSERT OR IGNORE INTO knowledge_evidence VALUES (?,?,?)', (target_record_id, passage_id, quote))
            payload.update(target_record_id=target_record_id, evidence_passage_id=passage_id, evidence_quote=quote)
            result = get_knowledge(db, target_record_id)
        elif action in {'accept', 'edit', 'supersede', 'answer'}:
            if not isinstance(record, dict):
                raise ValueError('Accepting requires explicit record arguments and authority')
            args = dict(record)
            confirmed = args.pop('user_intent_confirmed', False)
            if 'authority' not in args:
                raise ValueError('Reviewer must explicitly select authority; user messages may be tentative')
            if args['authority'] == 'user_decision' and confirmed is not True:
                raise ValueError('User-decision authority requires user_intent_confirmed=true after reading context')
            if args.get('verification') == 'fact_checked':
                raise ValueError('Candidate review does not perform independent fact checking; use save-record with its separate evidence trail')
            if 'passage_id' in args:
                raise ValueError('Candidate evidence passage cannot be replaced')
            args.setdefault('text', item['text'])
            args.setdefault('kind', item['proposed_kind'])
            args.setdefault('evidence_quote', item['text'])
            if action == 'edit' and args['text'] == item['text']:
                raise ValueError('Edit requires changed proposed record text')
            if action == 'supersede':
                if not target_record_id:
                    raise ValueError('Supersede requires the earlier target record')
                args['supersedes_id'] = target_record_id
            elif args.get('supersedes_id'):
                raise ValueError('Use the explicit supersede action')
            if action == 'answer':
                target = get_knowledge(db, target_record_id)
                if target['kind'] != 'unresolved_question' or target['project_id'] != item['project_id']:
                    raise ValueError('Answer target must be an open question in the same project')
            result = save_knowledge(db, passage_id=item['passage_id'], **args)
            if action == 'answer':
                add_knowledge_link(db, result['id'], 'answers', target_record_id,
                                   evidence_passage_id=item['passage_id'])
                result = get_knowledge(db, result['id'])
            payload.update(record_id=result['id'], record_arguments=args,
                           user_intent_confirmed=confirmed, target_record_id=target_record_id)
        status = 'pending' if action == 'defer' else 'dismissed' if action == 'reject' else 'reviewed'
        event = {'id': str(uuid4()), 'candidate_id': candidate_id, 'action': action,
                 'reviewer': reviewer.strip(), 'reason': reason,
                 'payload_json': json.dumps(payload, ensure_ascii=False, sort_keys=True), 'created_at': utc_now()}
        conn.execute('INSERT INTO candidate_review_events VALUES (?,?,?,?,?,?,?)', tuple(event.values()))
        conn.execute('UPDATE knowledge_candidates SET status=? WHERE id=?', (status, candidate_id))
    return {'status': status, 'event': event, 'record': result,
            'policy': 'Deliberate reviewer attestation recorded; no independent verification performed.'}
