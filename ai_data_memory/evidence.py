"""Bounded evidence expansion and passage fallback, without a semantic oracle.

Literal checklist coverage is separate from answering a natural-language question.
Neither lexical ranking nor an exact excerpt establishes independent factual truth.
"""
from datetime import datetime, timedelta, timezone
import json
import re

from .knowledge_search import search_knowledge
from .search import search_memory


def _size(packet):
    for _ in range(5):
        packet['context_chars'] = len(json.dumps(packet, ensure_ascii=False))
    return packet['context_chars']


def _old(value, cutoff):
    if not value:
        return True
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return date.tzinfo is None or date < cutoff
    except (TypeError, ValueError):
        return True


def _normal(text):
    return ' '.join(text.split()).casefold()


def _excerpt(text, query, capacity):
    """Return one contiguous, query-dense window; offsets refer to stored text.

    This is lexical selection, never a claim of semantic sufficiency. Retain the
    complete passage whenever it fits and preserve exact source characters.
    """
    if len(text) <= capacity:
        return text, 0
    terms = set(re.findall(r'\w{3,}', query.casefold()))
    hits = [m for m in re.finditer(r'\w+', text) if m.group().casefold() in terms]
    starts = {0, max(0, len(text) - capacity)}
    starts.update(max(0, min(len(text) - capacity, m.start() - capacity // 3)) for m in hits)
    # Sweep candidate windows once; rescanning every hit for every window
    # made repetitive long records quadratic.
    from collections import Counter
    counts=Counter();left=right=0;best=(-1,-1,0);start=0
    for candidate in sorted(starts):
        while right<len(hits) and hits[right].end()<=candidate+capacity:
            counts[hits[right].group().casefold()]+=1;right+=1
        while left<right and hits[left].start()<candidate:
            word=hits[left].group().casefold();counts[word]-=1
            if not counts[word]:del counts[word]
            left+=1
        score=(len(counts),right-left,-candidate)
        if score>best:best=score;start=candidate
    return text[start:start + capacity], start


def resolve_evidence(db, query, project_id=None, *, limit=8, max_context_chars=12000,
                     max_age_days=90, changing_topic=False, required_claims=None,
                     include_related=None, mode=None):
    from .concepts import attach_related
    packet = _resolve_evidence(db, query, project_id, limit=limit,
        max_context_chars=max_context_chars, max_age_days=max_age_days,
        changing_topic=changing_topic, required_claims=required_claims, mode=mode)
    return attach_related(db, packet, query, project_id, include_related, max_context_chars, mode=mode)


def _resolve_evidence(db, query, project_id=None, *, limit=8, max_context_chars=12000,
                     max_age_days=90, changing_topic=False, required_claims=None, mode=None):
    """Expand record support, then search passages independently of record hits.

    required_claims is an optional caller-defined list of exact text requirements.
    A supported result means literal coverage of that list in the returned text,
    not entailment of the query, completeness of an archive, or factual truth.
    Without a checklist, evidence remains coverage_not_reviewed. Callers must
    inspect the passages and make the semantic sufficiency judgment themselves.
    """
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('limit must be between 1 and 50')
    if type(max_context_chars) is not int or not 2000 <= max_context_chars <= 100000:
        raise ValueError('max_context_chars must be between 2000 and 100000')
    if type(max_age_days) is not int or max_age_days < 1:
        raise ValueError('max_age_days must be positive')
    if type(changing_topic) is not bool:
        raise ValueError('changing_topic must be a boolean')
    if required_claims is not None and (not isinstance(required_claims, list)
            or not required_claims or len(required_claims) > 32
            or any(not isinstance(c, str) or not c.strip() or len(c) > 1000 for c in required_claims)):
        raise ValueError('required_claims must contain 1 to 32 nonempty strings of at most 1000 characters')
    # Reserve room for evidence rather than allowing verbose records to consume
    # the whole packet. Their exact support is read from immutable passage IDs.
    records = search_knowledge(db, query, project_id=project_id, limit=limit,
                               max_context_chars=max(1000, max_context_chars // 2))
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    expanded, record_summaries = [], []
    for record in records['results']:
        flags = []
        if record.get('contradictions'):
            flags.append('conflicting_evidence')
        if any(record.get(f) for f in ('expired', 'review_due', 'historical')):
            flags.append('evidence_needs_fresh_verification')
        if record['verification'] != 'unverified' and _old(record.get('verified_at'), cutoff):
            flags.append('evidence_needs_fresh_verification')
        record_summaries.append({'record_id': record['id'], 'authority': record['authority'],
            'verification': record['verification'], 'flags': flags})
        rows = db.conn.execute('''SELECT p.id,p.source_version_id,p.text,p.role,p.created_at,
            v.source_id,v.source_updated_at,v.metadata_json,s.uri,c.project_id,
            h.source_version_id AS head FROM knowledge_evidence e
            JOIN passages p ON p.id=e.passage_id JOIN source_versions v ON v.id=p.source_version_id
            JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
            LEFT JOIN source_heads h ON h.source_id=s.id WHERE e.record_id=?
            ORDER BY p.id LIMIT ?''', (record['id'], limit)).fetchall()
        for row in rows:
            metadata = json.loads(row['metadata_json'])
            expanded.append({'passage_id': row['id'], 'source_version_id': row['source_version_id'],
                'source_id': row['source_id'], 'source_uri': row['uri'], 'project_id': row['project_id'],
                'text': row['text'], 'role': row['role'], 'source_created_at': row['created_at'],
                'source_updated_at': row['source_updated_at'],
                'current': row['head'] == row['source_version_id'],
                'partial_source': bool(metadata.get('partial', False)),
                'record_ids': [record['id']], 'authority': record['authority'],
                'verification': record['verification'], 'flags': list(flags),
                'retrieval_stage': 'knowledge_support'})
    # Always fall back: an answer checklist cannot establish that no better or
    # conflicting original evidence exists. Related records never suppress it.
    passages = search_memory(db, query, project_id=project_id, limit=limit, mode=mode)
    fallback = []
    for match in passages['results']:
        fallback.append({key: match[key] for key in ('passage_id', 'source_version_id',
            'source_id', 'source_uri', 'project_id', 'text', 'role', 'current', 'partial_source')})
        fallback[-1].update(source_created_at=match['created_at'],
            source_updated_at=match['source_updated_at'], record_ids=[],
            authority='user_statement' if match['role'] == 'user' else 'assistant_statement',
            verification='unverified', flags=[], retrieval_stage='passage_fallback')
        fallback[-1]['retrieval_channels'] = match.get('retrieval_channels', ['keyword'])
        if match.get('has_expired_decisions') or match.get('has_superseded_decisions'):
            fallback[-1]['flags'].append('decision_history_requires_review')
    by_id = {}
    for item in expanded:
        identity = item['passage_id']
        if identity in by_id:
            prior = by_id[identity]
            prior['record_ids'] = sorted(set(prior['record_ids'] + item['record_ids']))
            prior['flags'] = sorted(set(prior['flags'] + item['flags']))
        else:
            by_id[identity] = item
    # Passage fallback has first claim on the text budget. A related record's
    # large excerpt must not crowd out the better original search result.
    ordered = []
    seen = set()
    for item in fallback + expanded:
        identity = item['passage_id']
        if identity in seen:
            continue
        seen.add(identity)
        if identity in by_id:
            item = {**by_id[identity], 'retrieval_stage': item['retrieval_stage'],
                    **({'retrieval_channels': item['retrieval_channels']} if 'retrieval_channels' in item else {})}
        ordered.append(item)
    packet = {'query': query[:500], 'project_id': project_id[:300] if project_id else None, 'status': 'context_found',
        'evidence_state': 'coverage_not_reviewed', 'assessment_required': True,
        'assessment_scope': 'literal_checklist_only' if required_claims else 'semantic_review_required',
        'knowledge_candidates': [], 'evidence': [],
        'retrieval': {'knowledge_matches': len(records['results']),
            'knowledge_omitted': records['omitted_count'], 'expanded_passages': len(expanded),
            'passage_fallback_searched': True, 'passage_matches': len(fallback), 'omitted_count': 0},
        'coverage': {'checked': required_claims is not None, 'claims': []},
        'limitations': [], 'context_chars': 0, 'max_context_chars': max_context_chars,
        'policy': 'Candidate matches are not answers. Authority and verification remain source-specific. Scores are not truth probabilities.'}
    for key in ('requested_mode', 'effective_mode', 'indexing', 'fallback'):
        if key in passages:
            packet['retrieval'][key] = passages[key]
    # Exact support takes precedence over summaries that repeat its authority.
    # Reserve space for limitations and actionable follow-up handles.
    reserve = 350
    deferred = []
    oversized = []
    for item in ordered:
        item = dict(item)
        item['text_truncated'] = False
        packet['evidence'].append(item)
        excess = _size(packet) - (max_context_chars - reserve)
        if excess > 0:
            packet['evidence'].pop()
            oversized.append(item)
    # Prefer complete evidence to a prefix that can crowd out a shorter source.
    for item in oversized:
        packet['evidence'].append(item)
        excess = _size(packet) - (max_context_chars - reserve)
        if excess > 0:
            # Account for excerpt metadata before sizing the text itself.
            capacity = len(item['text']) - excess - 85
            if capacity >= 80:
                item['text'], item['text_offset'] = _excerpt(item['text'], query, capacity)
                item['text_truncated'] = True
                item['read_source_id'] = item['passage_id']
            else:
                packet['evidence'].pop()
                packet['retrieval']['omitted_count'] += 1
                deferred.append(item['passage_id'])
    if deferred or any(e['text_truncated'] for e in packet['evidence']):
        follow_up = {'tool': 'read_source', 'argument': 'id',
            'passage_ids': ([e['passage_id'] for e in packet['evidence'] if e['text_truncated']] + deferred)[:2],
            'guidance': 'Read truncated or deferred passages before relying on incomplete evidence.'}
        # Put the recovery route ahead of bulky evidence in the serialized hook.
        packet = {'follow_up': follow_up, **packet}
    for summary in record_summaries:
        # Record IDs and authority already travel with returned support. Keep
        # only unmatched candidates, and never displace source text for them.
        if any(summary['record_id'] in e['record_ids'] for e in packet['evidence']):
            continue
        packet['knowledge_candidates'].append(summary)
        if _size(packet) > max_context_chars - reserve:
            packet['knowledge_candidates'].pop()
            break
    # Claim text itself is caller input; keep the result compact with an index.
    if required_claims:
        for index, claim in enumerate(required_claims):
            supported_by = [e['passage_id'] for e in packet['evidence']
                            if _normal(claim) in _normal(e['text']) and e['current']]
            packet['coverage']['claims'].append({'index': index, 'covered_by': supported_by})
        covered = sum(bool(c['covered_by']) for c in packet['coverage']['claims'])
        packet['evidence_state'] = ('supported' if covered == len(required_claims)
            else 'partially_supported' if covered else 'insufficient_indexed_evidence')
        packet['assessment_required'] = True  # Semantic interpretation is never automated.
    elif not packet['evidence']:
        packet['evidence_state'] = 'insufficient_indexed_evidence'
    flags = {flag for e in packet['evidence'] for flag in e['flags']}
    if any(e['partial_source'] for e in packet['evidence']):
        packet['limitations'].append('partial_source_coverage')
    if changing_topic or 'evidence_needs_fresh_verification' in flags:
        packet['limitations'].append('fresh_verification_required')
        packet['evidence_state'] = 'evidence_needs_fresh_verification' if packet['evidence'] else packet['evidence_state']
    if 'conflicting_evidence' in flags:
        packet['evidence_state'] = 'conflicting_evidence'
    if packet['retrieval']['omitted_count'] or records['omitted_count'] or any(e['text_truncated'] for e in packet['evidence']):
        packet['limitations'].append('context_budget_or_candidate_limit')
    if not packet['evidence']:
        packet['status'] = 'research_required'
        packet['limitations'].append('no_returned_evidence_is_not_proof_of_no_prior_discussion')
    # Metadata/checklist growth can exceed the reserve with very small budgets.
    # Remove evidence and invalidate coverage rather than emit unsupported claims.
    while _size(packet) > max_context_chars and packet['evidence']:
        removed = packet['evidence'].pop()['passage_id']
        packet['retrieval']['omitted_count'] += 1
        deferred.append(removed)
        if 'context_budget_or_candidate_limit' not in packet['limitations']:
            packet['limitations'].append('context_budget_or_candidate_limit')
        prior = packet.get('follow_up', {}).get('passage_ids', [])
        follow_up = {'tool': 'read_source', 'argument': 'id',
            'passage_ids': list(dict.fromkeys([removed] + prior + deferred))[:2],
            'guidance': 'Read truncated or deferred passages before relying on incomplete evidence.'}
        # Adding these handles can itself require another removal. Refresh
        # inside the size loop, so its final bound includes recovery metadata.
        packet = {'follow_up': follow_up, **{k: v for k, v in packet.items() if k != 'follow_up'}}
        for claim in packet['coverage']['claims']:
            claim['covered_by'] = [p for p in claim['covered_by'] if p != removed]
        packet['evidence_state'] = 'coverage_not_reviewed'
        if not packet['evidence']:
            packet['status'] = 'research_required'
            if 'no_returned_evidence_is_not_proof_of_no_prior_discussion' not in packet['limitations']:
                packet['limitations'].append('no_returned_evidence_is_not_proof_of_no_prior_discussion')
    while _size(packet) > max_context_chars and packet['knowledge_candidates']:
        packet['knowledge_candidates'].pop()
    while _size(packet) > max_context_chars and packet['coverage']['claims']:
        packet['coverage']['claims'].pop()
        packet['coverage']['details_omitted'] = True
        packet['evidence_state'] = 'coverage_not_reviewed'
    if not packet['evidence']:
        packet['status'] = 'research_required'
        packet['evidence_state'] = 'insufficient_indexed_evidence'
    _size(packet)
    return packet
