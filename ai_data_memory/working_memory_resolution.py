"""Derive current memory from immutable evidence, without newest-wins authority."""
from copy import deepcopy
from datetime import datetime, timezone
import re
from .decision_resolution import _correction, _direct, _norm, _subject
_UNCERTAIN = re.compile(r"\b(if|unless|might|could|would|may|never|hypothetical|example|suggest|don't|do not|not to|should we|can we)\b", re.I)


def _stamp(record):
    try:
        parsed = datetime.fromisoformat(str(record.get('source_created_at') or record.get('created_at')).replace('Z', '+00:00'))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (TypeError, ValueError):
        return None


def _before(old, new):
    a, b = _stamp(old), _stamp(new)
    if a is not None and b is not None and a != b:
        return a < b
    if old.get('source_version_id') and old.get('source_version_id') == new.get('source_version_id'):
        a, b = old.get('ordinal'), new.get('ordinal')
        return type(a) is int and type(b) is int and a < b
    return False


def _user(record):
    return (record.get('speaker', record.get('role')) == 'user'
            and record.get('authority') in {'user_statement', 'user_decision'}
            and record.get('source_kind', 'chat') == 'chat'
            and bool(record.get('quote') or record.get('evidence_quote'))
            and bool(record.get('passage_id')))


def _scope(record):
    family = 'choice' if record.get('kind') in {'decision', 'preference'} else record.get('kind')
    predicate = _norm(record.get('predicate') or 'is')
    if family == 'choice' and predicate in {'is', 'use', 'uses', 'choice', 'prefer', 'select'}:
        predicate = 'choice'
    return record.get('project_id'), family, _subject(record.get('subject', '')), predicate


def _explicit_correction(record):
    quote = str(record.get('quote') or record.get('evidence_quote') or '').strip()
    item = dict(record, text=quote, role=record.get('speaker', record.get('role')))
    if not _user(record) or not _direct(item) or _UNCERTAIN.search(quote):
        return None
    correction = _correction(quote)
    if correction is None:
        return None
    subject, old, new, evidence = correction
    if subject != _subject(record.get('subject', '')) or new != _norm(record.get('value', '')):
        return None
    return subject, old, new, evidence


def resolve_working_memory(records, *, project_id=None, now=None):
    """Return records/current/history/unresolved/proposals/reports/conflicts/links.

    Inputs follow working_memory.py. Derived views are rebuildable; no input,
    source history, verification, or database is changed. Model-supplied links
    alone never supersede a decision. Source quotes must already be validated by
    the ingestion layer against their actual passages.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    elif isinstance(now, str):
        now = datetime.fromisoformat(now.replace('Z', '+00:00'))
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('now must have a timezone')
    rows = [deepcopy(r) for r in records if isinstance(r, dict)
            and (project_id is None or r.get('project_id') == project_id)]
    links, conflicts, unresolved = [], [], []
    identities = set()
    for row in rows:
        identity = row.get('id')
        if not identity or identity in identities:
            raise ValueError('Working memory record IDs must be present and unique')
        identities.add(identity)
        state = 'current' if _user(row) else 'proposal' if row.get('authority') == 'assistant_suggestion' else 'report'
        if row.get('current') is False or row.get('source_current') is False:
            state = 'historical_source'
        if row.get('valid_until'):
            try:
                deadline = datetime.fromisoformat(str(row['valid_until']).replace('Z', '+00:00'))
                if deadline.tzinfo is None:
                    raise ValueError('naive')
                if deadline <= now:
                    state = 'expired'
            except (ValueError, TypeError):
                state = 'unresolved_evidence'
        row['resolution'] = dict(status=state, superseded_by=[], basis='source authority; recency alone is not replacement')
    ordered = sorted(rows, key=lambda r: (_stamp(r) or datetime.min.replace(tzinfo=timezone.utc), r.get('ordinal') if type(r.get('ordinal')) is int else -1, str(r['id'])))
    for row in ordered:
        if row['resolution']['status'] != 'current':
            continue
        parsed = _explicit_correction(row)
        if parsed is None:
            if row.get('supersedes_id'):
                row['resolution']['unsupported_supersedes_id'] = row['supersedes_id']
            continue
        subject, previous, value, evidence = parsed
        matches = [old for old in rows if old['id'] != row['id']
                   and old['resolution']['status'] == 'current' and _user(old)
                   and _scope(old) == _scope(row) and _norm(old.get('value', '')) == previous
                   and _before(old, row)]
        if row.get('supersedes_id'):
            matches = [old for old in matches if old['id'] == row['supersedes_id']]
        if not matches:
            row['resolution'].update(status='unresolved_correction', missing_previous_value=previous)
            unresolved.append(dict(record_id=row['id'], reason='No earlier same-scope source supports previous value', evidence_quote=evidence))
            continue
        row['resolution'].update(basis='explicit_user_correction', previous_value=previous)
        for old in matches:
            old['resolution'].update(status='superseded', basis='explicit_user_correction')
            old['resolution']['superseded_by'].append(row['id'])
            links.append(dict(from_id=row['id'], to_id=old['id'], relation='supersedes', passage_id=row['passage_id'], evidence_quote=evidence))
    groups = {}
    for row in rows:
        scope = _scope(row)
        if row['resolution']['status'] == 'current' and _user(row) and scope[2] and _norm(row.get('value', '')):
            groups.setdefault(scope, []).append(row)
    for scope, group in groups.items():
        if len({_norm(row.get('value', '')) for row in group}) < 2:
            continue
        conflict = dict(project_id=scope[0], subject=scope[2], record_ids=[row['id'] for row in group], reason='Different supported values without explicit replacement')
        conflicts.append(conflict)
        for row in group:
            row['resolution'].update(status='unresolved_conflict', basis=conflict['reason'])
    return dict(records=rows,
                current=[r for r in rows if r['resolution']['status'] == 'current'],
                history=[r for r in rows if r['resolution']['status'] in {'superseded', 'historical_source', 'expired'}],
                unresolved=[r for r in rows if r['resolution']['status'].startswith('unresolved')],
                proposals=[r for r in rows if r['resolution']['status'] == 'proposal'],
                reports=[r for r in rows if r['resolution']['status'] == 'report'],
                links=links, conflicts=conflicts, unresolved_corrections=unresolved,
                policy='Derived from original evidence; no latest-wins, authority promotion, or destructive history updates.')
