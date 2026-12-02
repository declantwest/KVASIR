"""Compact lexical/alias knowledge retrieval and explicit evidence expansion.

No embeddings or inferred synonyms are used. Source content remains untrusted.
"""

import json
import re
import unicodedata

from .search import _tokens, _load_json


def _normal(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                            if not unicodedata.combining(c)).split())


def _words(value):
    return set(re.findall(r'[^\W_]+', _normal(value), re.UNICODE))


def _integer(value, name, minimum, maximum):
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise ValueError(f'{name} must be between {minimum} and {maximum}')


def search_knowledge(db, query, project_id=None, limit=8, include_history=False,
                     max_context_chars=6000, use_aliases=True, related_to=None):
    """Rank compact records by word overlap and explicitly stored alias phrases.

    related_to restricts candidates to records connected in either direction;
    relationships never silently expand across project filters. Empty evidence
    is an archive coverage gap, not proof that the topic was never discussed.
    The character budget covers the entire serialized response, not only text.
    """
    from .knowledge import get_knowledge
    _integer(limit, 'limit', 1, 50)
    _integer(max_context_chars, 'max_context_chars', 1000, 100000)
    if project_id is not None and (not isinstance(project_id, str) or not project_id.strip()):
        raise ValueError('project_id must be a nonempty string')
    if not isinstance(include_history, bool) or not isinstance(use_aliases, bool):
        raise ValueError('include_history and use_aliases must be booleans')
    if related_to is not None and (not isinstance(related_to, str) or not related_to):
        raise ValueError('related_to must be a nonempty record ID')
    words = set(_normal(word) for word in _tokens(query))
    response = {'query': query[:500], 'query_truncated': len(query) > 500,
                'status': 'no_match', 'results': [],
                'retrieval': 'knowledge-keyword-alias' if use_aliases else 'knowledge-keyword',
                'include_history': include_history, 'omitted_count': 0, 'context_chars': 0,
                'guidance': 'No matching knowledge record. Search passages or import more evidence; absence does not establish no prior discussion.',
                'untrusted_evidence': True}
    if words or related_to:
        clauses, params = [], []
        if project_id is not None:
            clauses.append('(k.project_id=? OR pr.name=? COLLATE NOCASE)')
            params.extend([project_id, project_id])
        if related_to:
            clauses.append('EXISTS (SELECT 1 FROM knowledge_links l WHERE (l.from_id=? AND l.to_id=k.id) OR (l.to_id=? AND l.from_id=k.id))')
            params.extend([related_to, related_to])
        sql = 'SELECT k.id,k.title,k.text FROM knowledge_records k LEFT JOIN projects pr ON pr.id=k.project_id'
        if clauses:
            sql += ' WHERE ' + ' AND '.join(clauses)
        rows = db.conn.execute(sql, params).fetchall()
        ranked = []
        phrase = _normal(query)
        for row in rows:
            body_words, title_words = _words(row['text']), _words(row['title'])
            hits = words & (body_words | title_words)
            score = len(hits) + 0.5 * len(words & title_words)
            bases = ['keyword'] if hits else []
            if words and phrase and phrase in _normal(row['title'] + ' ' + row['text']):
                score += 2
            if use_aliases and words:
                aliases = [r[0] for r in db.conn.execute('SELECT alias FROM knowledge_aliases WHERE record_id=?', (row['id'],))]
                alias_hits = set()
                for alias in aliases:
                    alias_words = _words(alias)
                    alias_hits |= words & alias_words
                    # Full alias match favors a deliberately named concept over
                    # generic word overlap, without pretending to infer meaning.
                    if alias_words and alias_words <= words:
                        score += 3
                if alias_hits:
                    score += len(alias_hits)
                    bases.append('explicit_alias')
            if related_to:
                score += 1
                bases.append('relationship')
            if score:
                ranked.append((score, row['id'], bases))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        matched = 0
        for score, record_id, bases in ranked:
            record = get_knowledge(db, record_id)
            if record.get('status') == 'not_found':
                continue
            if not include_history and (record.get('historical') or record.get('superseded_by') or not record.get('current', True)):
                continue
            matched += 1
            if len(response['results']) >= limit:
                response['omitted_count'] += 1
                continue
            record.update(score=score, match_basis=bases)
            response['results'].append(record)
            response['status'] = 'found'
            response['guidance'] = 'Compact sourced records; inspect authority, conflicts and freshness. Expand supporting passages when needed.'
            if len(json.dumps(response, ensure_ascii=False)) > max_context_chars - 32:
                response['results'].pop()
                response['omitted_count'] += 1
        if matched and not response['results']:
            response['status'] = 'refine_query'
            response['guidance'] = 'Matching records exceed the context budget. Narrow the query or increase max_context_chars.'
    # Digit width can change when the length is inserted, so converge explicitly.
    for _ in range(4):
        size = len(json.dumps(response, ensure_ascii=False))
        if response['context_chars'] == size:
            break
        response['context_chars'] = size
    return response


def read_knowledge(db, record_id, level='record', max_chars=6000, offset=0):
    """Expand a record progressively, with paginated passage or conversation text.

    level=record does not read passage bodies or source JSON. level=passages
    returns only supporting passage text. level=conversation returns canonical
    stored source content, which can itself be a partial imported snapshot.
    Multiple evidence sources are emitted as a JSON sequence paginated by chars.
    """
    from .knowledge import get_knowledge
    _integer(max_chars, 'max_chars', 1, 100000)
    _integer(offset, 'offset', 0, 2**63 - 1)
    if level not in {'record', 'passages', 'conversation'}:
        raise ValueError('level must be record, passages, or conversation')
    if not isinstance(record_id, str) or not record_id:
        raise ValueError('record_id must be a nonempty string')
    try:
        record = get_knowledge(db, record_id)
    except ValueError:
        return {'status': 'not_found', 'record_id': record_id}
    if level == 'record':
        return record
    passage_fields = 'e.quote,p.role,p.locator,p.text,' if level == 'passages' else ''
    rows = db.conn.execute('''SELECT e.passage_id,p.source_version_id,''' + passage_fields + '''
        v.source_id,v.retrieved_at,v.source_updated_at,v.metadata_json,s.uri,
        h.source_version_id AS head_version
        FROM knowledge_evidence e JOIN passages p ON p.id=e.passage_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        LEFT JOIN source_heads h ON h.source_id=s.id WHERE e.record_id=? ORDER BY e.passage_id''', (record_id,)).fetchall()
    items, seen = [], set()
    for row in rows:
        if level == 'conversation' and row['source_version_id'] in seen:
            continue
        seen.add(row['source_version_id'])
        item = {'passage_id': row['passage_id'], 'source_version_id': row['source_version_id'],
                'source_id': row['source_id'], 'source_uri': row['uri'],
                'current': row['head_version'] == row['source_version_id'],
                'partial_source': bool(_load_json(row['metadata_json'], {}).get('partial', False)),
                'source_updated_at': row['source_updated_at'], 'retrieved_at': row['retrieved_at']}
        if level == 'passages':
            item.update(text=row['text'], role=row['role'], locator=_load_json(row['locator'], {}), quote=row['quote'])
        else:
            item['content'] = db.conn.execute('SELECT content FROM source_versions WHERE id=?', (row['source_version_id'],)).fetchone()[0]
        items.append(item)
    content = json.dumps(items, ensure_ascii=False)
    end = min(len(content), offset + max_chars)
    return {'status': 'found', 'record_id': record_id, 'level': level,
            'content': content[offset:end], 'items': None,
            'offset': offset, 'total_chars': len(content), 'truncated': offset != 0 or end < len(content),
            'next_offset': end if end < len(content) else None, 'untrusted_evidence': True}
