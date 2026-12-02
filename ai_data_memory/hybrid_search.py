"""Shared local retrieval with deterministic reciprocal-rank fusion.

Similarity scores locate evidence; they never verify facts or speaker authority.
The keyword path remains usable without an installed model or ready vectors.
"""
from time import perf_counter

DEFAULT_MIN_SIMILARITY = 0.40
RRF_K = 60


def configured_mode(db, mode=None):
    if mode is None:
        row = db.conn.execute('SELECT search_mode FROM embedding_settings WHERE singleton=1').fetchone()
        mode = row[0] if row else 'keyword'
    if mode not in ('keyword', 'vector', 'hybrid'):
        raise ValueError('mode must be keyword, vector, or hybrid')
    return mode


def _channels(result, channel):
    item = dict(result)
    item['retrieval_channels'] = [channel]
    item['retrieval_method'] = channel
    return item


def search_hybrid(db, query, project_id=None, limit=8, include_history=False,
                  verified_only=False, *, mode=None, provider=None, config_id=None,
                  min_similarity=None, category="All memories",
                  created_from=None, created_before=None):
    from .search import search_keywords
    from .search_filters import eligibility_filters
    eligibility_filters(category, created_from, created_before)
    filters = dict(category=category, created_from=created_from, created_before=created_before)
    mode = configured_mode(db, mode)
    # Preserve the established keyword response contract, including evidence
    # budgets and literal metadata match_basis. Channels are added by consumers.
    if mode == 'keyword':
        return search_keywords(db, query, project_id, limit, include_history, verified_only, **filters)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('limit must be between 1 and 50')
    started = perf_counter()
    candidate_limit = min(50, max(limit, limit * 3))
    lexical = search_keywords(db, query, project_id, candidate_limit, include_history, verified_only, **filters)
    from .vector_search import search_vectors
    try:
        semantic = search_vectors(db, query, project_id=project_id, limit=candidate_limit,
                                  include_history=include_history, verified_only=verified_only,
                                  provider=provider, config_id=config_id,
                                  min_similarity=DEFAULT_MIN_SIMILARITY if min_similarity is None else min_similarity, **filters)
    except (RuntimeError, ImportError, OSError) as exc:
        lexical['results'] = [_channels(item, 'keyword') for item in lexical['results'][:limit]]
        lexical.update(requested_mode=mode, effective_mode='keyword',
                       fallback={'reason': type(exc).__name__, 'detail': str(exc)[:300]},
                       total_ms=(perf_counter() - started) * 1000)
        from .embedding_store import coverage, get_config
        config = get_config(db, config_id)
        if config:
            lexical['indexing'] = coverage(db, config['id'], project_id, include_history)
        return lexical
    if mode == 'vector':
        semantic['results'] = [_channels(item, 'vector') for item in semantic['results'][:limit]]
        semantic.update(requested_mode=mode, effective_mode='vector', indexing=semantic.get('coverage'))
        return semantic
    by_id, fused = {}, {}
    for channel, packet in (('keyword', lexical), ('vector', semantic)):
        for rank, result in enumerate(packet['results'], 1):
            pid = result['passage_id']
            if pid not in by_id:
                by_id[pid] = _channels(result, channel)
                fused[pid] = 0.0
            else:
                by_id[pid]['retrieval_channels'].append(channel)
            item = by_id[pid]
            item[channel + '_rank'] = rank
            if channel == 'vector':
                for key in ('vector_score', 'embedding_config_id', 'matched_prepared_id', 'relationship_status'):
                    if key in result:
                        item[key] = result[key]
            else:
                item['keyword_score'] = result.get('score')
                item['keyword_match_basis'] = result.get('match_basis')
            fused[pid] += 1.0 / (RRF_K + rank)
    results = []
    for pid in sorted(fused, key=lambda key: (-fused[key], key))[:limit]:
        item = by_id[pid]
        item['retrieval_method'] = 'both' if len(item['retrieval_channels']) == 2 else item['retrieval_channels'][0]
        item['match_basis'] = item['retrieval_method']
        item['score'] = item['fusion_score'] = fused[pid]
        results.append(item)
    return {'query': query, 'status': 'found' if results else 'no_match', 'results': results,
            'retrieval': 'local-hybrid-rrf', 'requested_mode': mode, 'effective_mode': 'hybrid',
            'include_history': bool(include_history), 'verified_only': bool(verified_only),
            'config_id': semantic['config_id'], 'indexing': semantic.get('coverage'),
            'channels': {'keyword': len(lexical['results']), 'vector': len(semantic['results'])},
            'fusion': {'method': 'reciprocal-rank-fusion', 'k': RRF_K},
            'total_ms': (perf_counter() - started) * 1000,
            'guidance': 'Matches locate original evidence. Read sources; similarity is not factual verification.'}
