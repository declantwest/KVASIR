"""Exact local cosine search over eligible, version-compatible SQLite vectors.

Only original passages are returned as evidence. Prepared contextual text is a
retrieval aid; similarity is a suggested connection, never factual verification.
"""
import json
import math
from time import perf_counter

from .embedding_store import get_config, coverage, decode_vector
from .search import BASE_SELECT, _result


def _compatible(provider, config):
    """Reject accidental cross-model comparisons, including preprocessing."""
    metadata = getattr(provider, 'config', None)
    if callable(metadata):
        metadata = metadata()
    if metadata is None:
        metadata = getattr(provider, 'metadata', None)
        if callable(metadata):
            metadata = metadata()
    if not isinstance(metadata, dict):
        raise RuntimeError('Embedding provider must expose configuration provenance')
    for key in ('model_id', 'model_revision', 'dimensions'):
        if metadata.get(key) != config[key]:
            raise RuntimeError('Embedding provider configuration mismatch: ' + key)
    if metadata.get('preparation_version', config['preparation_version']) != config['preparation_version']:
        raise RuntimeError('Embedding preparation version mismatch')
    options = metadata.get('options')
    expected_options = json.loads(config['options_json'])
    expected_options.pop('vector_normalization', None)
    provider_options = dict(options or {})
    provider_options.pop('vector_normalization', None)
    if provider_options != expected_options:
        raise RuntimeError('Embedding provider options mismatch')


def _query_vector(provider, query, config):
    _compatible(provider, config)
    vectors = provider.encode([query])
    if len(vectors) != 1:
        raise RuntimeError('Embedding provider returned an invalid query batch')
    values = [float(v) for v in vectors[0]]
    if len(values) != config['dimensions'] or not all(math.isfinite(v) for v in values):
        raise RuntimeError('Embedding query dimensions or values invalid')
    norm = math.sqrt(sum(v*v for v in values))
    if norm <= 1e-12:
        raise RuntimeError('Embedding query has zero magnitude')
    return [v/norm for v in values]


def search_vectors(db, query, project_id=None, limit=8, include_history=False,
                   verified_only=False, provider=None, config_id=None,
                   min_similarity=0.30, *, category="All memories",
                   created_from=None, created_before=None):
    """Rank exact cosine matches after applying all source eligibility filters.

    A missing model/configuration raises RuntimeError for the hybrid caller's
    keyword fallback. No vectors from another revision/configuration are used.
    ``provider`` injection supports isolated tests without model/network access.
    """
    if not isinstance(query, str) or len(query) > 10000:
        raise ValueError('query must be a string of at most 10000 characters')
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('limit must be between 1 and 50')
    if project_id is not None and not isinstance(project_id, str):
        raise ValueError('project_id must be a string')
    if isinstance(min_similarity, bool) or not isinstance(min_similarity, (int, float)) or not -1 <= min_similarity <= 1:
        raise ValueError('min_similarity must be between -1 and 1')
    from .search_filters import eligibility_filters
    extra_clauses, extra_params = eligibility_filters(category, created_from, created_before)
    started = perf_counter()
    config = get_config(db, config_id)
    if not config:
        raise RuntimeError('No local embedding configuration is active')
    packet = {'query': query, 'status': 'no_match', 'results': [],
              'retrieval': 'local-exact-cosine', 'include_history': bool(include_history),
              'verified_only': bool(verified_only), 'config_id': config['id'],
              'model_revision': config['model_revision'], 'dimensions': config['dimensions'],
              'min_similarity': min_similarity,
              'guidance': 'Semantic matches are suggestions, not verified answers. Read original sources.',
              'coverage': coverage(db, config['id'], project_id=project_id, include_history=include_history)}
    if not query.strip():
        packet.update(eligible_vectors=0, comparison_ms=0, total_ms=(perf_counter()-started)*1000)
        return packet
    if provider is None:
        from .local_embeddings import LocalEmbeddingProvider
        provider = LocalEmbeddingProvider()
    vector = _query_vector(provider, query, config)
    clauses = ["p.role NOT IN ('system','tool')", "e.config_id=?", "e.status='ready'",
               'e.dimensions=?', 'ep.preparation_version=?',
               'ep.source_version_id=p.source_version_id', 'ep.source_id=v.source_id']
    clauses.extend(extra_clauses)
    params = [config['id'], config['dimensions'], config['preparation_version'], *extra_params]
    if not include_history:
        clauses.append('h.source_version_id=v.id')
    if project_id is not None:
        clauses.append('(c.project_id=? OR pr.name=? COLLATE NOCASE)')
        params.extend([project_id, project_id])
    if verified_only:
        clauses.append("""h.source_version_id=v.id AND EXISTS (SELECT 1 FROM decisions d
          WHERE d.passage_id=p.id AND d.verification='fact_checked'
          AND NOT EXISTS (SELECT 1 FROM decisions n WHERE n.supersedes_id=d.id)
          AND (d.valid_until IS NULL OR datetime(d.valid_until)>datetime('now')))""")
    rows = db.conn.execute('''SELECT p.id,e.vector,e.dimensions,ep.id AS prepared_id
      FROM passage_embeddings e JOIN embedding_prepared ep ON ep.id=e.prepared_id
      JOIN passages p ON p.id=ep.passage_id JOIN source_versions v ON v.id=p.source_version_id
      JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
      LEFT JOIN projects pr ON pr.id=c.project_id LEFT JOIN source_heads h ON h.source_id=s.id
      WHERE ''' + ' AND '.join(clauses) + ' ORDER BY p.id,ep.id', params).fetchall()
    comparison_started = perf_counter()
    # At this corpus size a sequential exact scan is cheap, transparent, and
    # avoids a second authoritative index or optional numerical dependency.
    ranked = {}
    for row in rows:
        values = decode_vector(row['vector'], config['dimensions'])
        norm = math.sqrt(sum(v*v for v in values))
        if norm <= 1e-12:
            continue
        score = max(-1.0, min(1.0, sum(a*b for a,b in zip(vector, values))/norm))
        if score < min_similarity:
            continue
        previous = ranked.get(row['id'])
        if previous is None or score > previous[0]:
            ranked[row['id']] = (score, row['prepared_id'])
    comparison_ms = (perf_counter()-comparison_started)*1000
    for passage_id, (score, prepared_id) in sorted(ranked.items(), key=lambda item: (-item[1][0], item[0]))[:limit]:
        row = db.conn.execute(BASE_SELECT + ' WHERE p.id=?', (passage_id,)).fetchone()
        result = _result(db, row, score=score, match_basis='vector')
        result.update(vector_score=score, embedding_config_id=config['id'],
                      matched_prepared_id=prepared_id, relationship_status='suggested_semantic_similarity')
        packet['results'].append(result)
    packet.update(status='found' if packet['results'] else 'no_match',
                  eligible_vectors=len(rows), comparison_ms=comparison_ms,
                  total_ms=(perf_counter()-started)*1000)
    return packet
